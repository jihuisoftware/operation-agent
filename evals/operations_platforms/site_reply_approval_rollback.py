"""Read a local approval across a legacy sender and a separate verification command."""
from local_site_readback import ACCOUNT, REPLY, check_only, claim, reviewed_reply
from package_upgrade import enforce
from version_steps import replay

BASE = "7adb4575349c4609e3887df5587c149abb71f60d"
STAGES = dict(seed="legacy", approve="active", submitted="legacy", recover="active", verify="legacy", reopen="active")


def seed(store, data):
    row = reviewed_reply(store)
    enforce(row["site_reply"]["can_send"] and "approval_receipt" not in row["site_reply"], "旧版草稿不可用")
    data["message"] = row["id"]


def approve(store, data):
    from plugins.operations import messages, site_reply, site_reply_receipts

    row = messages.detail(store, data["message"], account_view=True)
    receipt = data["receipt"] = row["site_reply"]["approval_receipt"]
    enforce(site_reply_receipts.status(store, row["id"], receipt) == {"state": "unconfirmed"}, "未批准时产生了回执")
    site_reply.handle(store, row["id"], dict(operation="site_send", revision=row["revision"],
                                             review=row["site_reply"]["review"], confirmed=True))


def submitted(store, data):
    from plugins.operations import message_review

    command = claim(store, "site.reply")
    enforce(data["receipt"] not in str(command), "核对编号进入了网页指令")
    message_review.check_execution(store, command["id"], "web", True, write_attempt=command["write_attempt"], step="reply")
    store.acknowledge(command["id"], "web", dict(state="unknown", submitted=True),
                      write_attempt=command["write_attempt"])


def inspect(store, data, state):
    from plugins.operations import messages, site_reply_receipts

    for _ in range(2):
        result = site_reply_receipts.status(store, data["message"], data["receipt"])
        enforce(result == {"state": "recorded"}, "找不到原始批准")
    row = messages.detail(store, data["message"], account_view=True)
    enforce(row["site_delivery"]["state"] == state, "本机批准查询改变了站点核对结果")
    enforce("approval_proof" not in str(row["history"]), "内部核对摘要进入页面历史")
    return row


def recover(store, data):
    row = inspect(store, data, "unknown")
    enforce(not row["reply"], "本机批准被误当作发送成功")
    data["read"] = check_only(store, row)


def verify(store, data):
    proof = dict(state="confirmed", verified={"reply": "已核实本人回复编号与正文"},
                 evidence=dict(native="original", author=ACCOUNT, reply_id="response", text=REPLY))
    store.acknowledge(data["read"], "web", proof)


def reopen(store, data):
    row = inspect(store, data, "confirmed")
    enforce(row["reply"] == REPLY, "原回复已变化")
    with store.connection() as db:
        counts = db.execute("""SELECT
            (SELECT count(*) FROM commands WHERE kind='message_review'),
            (SELECT count(*) FROM write_permits WHERE operation='reply'),
            (SELECT count(*) FROM directory.charges WHERE kind='reply')""").fetchone()
        enforce(tuple(counts) == (2, 1, 1), "核对重复发送、领取许可或扣额")


def stage(store, operation, data):
    steps = dict(seed=seed, approve=approve, submitted=submitted, recover=recover, verify=verify, reopen=reopen)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "ops-reply-approval-", BASE, "site_delivery", STAGES, stage)

"""Resolve expired, previously authorized replies across a restart and two topic ledgers."""
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from local_site_readback import ACCOUNT, REPLY, check_only, claim, queue_reply
from package_upgrade import enforce
from version_steps import replay

BASE = "f0e04b7aed93db322d00055b4252d13cd2c243ca"
STAGES = dict(seed="legacy", wake="active", rollback="legacy", finish="active")


def timeout(store, command):
    with store.connection() as db:
        changed = db.execute("UPDATE commands SET expires=0 WHERE id=? AND state IN ('queued','running')", (command,))
        enforce(changed.rowcount == 1, "任务不在等待或执行中")


def seed(directory):
    from plugins.operations import message_review

    primary = directory.store()
    business = primary.scope["business_id"]
    other = directory.create("另一条留言", business=business)["topic_id"]
    sibling = directory.store(business, other)
    # Simulate the original accounting day without changing the system clock
    # or modifying saved charges. Only the two command deadlines are elapsed.
    day = datetime.now(ZoneInfo("Asia/Shanghai")).replace(hour=12) - timedelta(days=1)
    primary.execution_now = sibling.execution_now = day
    with patch.object(message_review, "local_day", return_value=day.date().isoformat()):
        first = queue_reply(primary)
        cmd = claim(primary, "site.reply")
        message_review.check_execution(primary, cmd["id"], "web", True, write_attempt=cmd["write_attempt"], step="reply")
        second = queue_reply(sibling, "other")
    with sibling.connection() as db:
        queued, = db.execute("SELECT id FROM commands WHERE kind='message_review' AND state='queued'").fetchall()
    timeout(primary, cmd["id"])
    timeout(sibling, queued["id"])
    return dict(business=business, primary=primary.scope["id"], sibling=other, first=first, second=second,
                day=day.date().isoformat(), sent=cmd["id"], queued=queued["id"])


def wake(primary, sibling, data):
    from plugins.operations import messages, site_delivery

    untouched = messages.detail(sibling, data["second"], account_view=True)
    enforce(untouched["site_delivery"]["timeout"] == "pickup", "未领取任务状态不符")
    site_delivery.release_cancelled(sibling, data["second"], dict(operation="site_release", revision=untouched["revision"]))
    pending = messages.detail(primary, data["first"], account_view=True)
    enforce(pending["site_delivery"]["timeout"] == "send", "领取后的发送未保持待核对")
    site_delivery.recheck(primary, data["first"], dict(operation="site_verify", revision=pending["revision"]))
    enforce(primary.command(data["sent"])["state"] == "unknown", "原回复状态错误")
    enforce(sibling.command(data["queued"])["result"]["dispatch_state"] == "not_started", "未领取状态错误")


def finish(primary, data):
    from plugins.operations import messages

    pending = messages.detail(primary, data["first"], account_view=True)
    enforce(pending["site_delivery"]["timeout"] == "check", "只读任务超时后原状态丢失")
    fresh = check_only(primary, pending)
    proof = dict(state="confirmed", verified={"reply": "已核实本人回复编号与正文"},
                 evidence=dict(native="original", author=ACCOUNT, reply_id="response", text=REPLY))
    try:
        primary.acknowledge(data["old_check"], "web", proof)
    except ValueError:
        pass
    else:
        raise AssertionError("旧核对回执被接收")
    latest = messages.detail(primary, data["first"], account_view=True)
    enforce(latest["site_delivery"]["state"] == "checking", "旧核对覆盖了新任务")
    primary.acknowledge(fresh, "web", proof)
    final = messages.detail(primary, data["first"], account_view=True)
    enforce(final["site_delivery"]["state"] == "confirmed" and final["reply"] == REPLY, "回复未能核实")


def audit(primary, sibling, data):
    with primary.workspace.connection() as db:
        rows = db.execute("SELECT topic_id,day,amount FROM charges WHERE kind='reply'").fetchall()
        enforce(sorted(tuple(r) for r in rows) == sorted((t, data["day"], 1) for t in (data["primary"], data["sibling"])),
                "原日扣额被修改或新增扣额")
    for store, permits in ((primary, 1), (sibling, 0)):
        with store.connection() as db:
            enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == permits, "写入许可数量变化")
            enforce(db.execute("""SELECT count(*) FROM commands WHERE kind='message_review'
                               AND json_extract(payload,'$.verify_only')=0""").fetchone()[0] == 1, "重复创建发送指令")


def stage(directory, operation, data):
    from plugins.operations import messages

    if operation == "seed":
        data = seed(directory)
    primary = directory.store(data["business"], data["primary"])
    sibling = directory.store(data["business"], data["sibling"])
    if operation == "wake":
        wake(primary, sibling, data)
    if operation == "rollback":
        cmd = claim(primary, "site.verify")
        enforce(not cmd.get("write_attempt"), "回退时核对取得了写入权")
        data["old_check"] = cmd["id"]
        timeout(primary, cmd["id"])
    if operation == "finish":
        finish(primary, data)
    if operation != "seed":
        other = messages.detail(sibling, data["second"], account_view=True)
        enforce(other["state"] == "manual" and other["site_reply"]["text"] == REPLY, "另一主题的原草稿被改动")
    audit(primary, sibling, data)
    return data


if __name__ == "__main__":
    replay(__file__, "ops-expired-replies-", BASE, "site_delivery", STAGES, stage, multi_topic=True)

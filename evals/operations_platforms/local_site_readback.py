"""Four offline package processes, one synthetic reply permit and two read-only checks."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline
from version_steps import _run

SITE = "douyin"
ACCOUNT = "123"
REPLY = "周六开放。"
STAGES = ("seed", "upgrade", "rollback", "return")


def observe(store, account):
    from plugins.operations import login_status

    store.claim("fixture", busy=True, web_protocol=1)
    login_status.observe(store, dict(platform=SITE, state="logged_in", account_id=account, worker="fixture"))


def claim(store, intent):
    from plugins.operations import workspace_broker

    result = workspace_broker.poll(store.workspace, store.scope["account"], "web", False,
                                   read_protocol=2, write_protocol=1, site_reply_protocol=1, web_protocol=1)
    command = result["command"]
    enforce(command and command["intent"] == intent, "指令不符合预期")
    return command


def check_only(store, row):
    from plugins.operations import message_review, site_delivery

    site_delivery.recheck(store, row["id"], dict(operation="site_verify", revision=row["revision"]))
    command = claim(store, "site.verify")
    enforce(not command.get("write_attempt"), "只读检查取得写入凭据")
    message_review.check_execution(store, command["id"], "web")
    return command["id"]


def reviewed_reply(store, native="original"):
    from plugins.operations import messages, site_notifications, site_reply
    from plugins.operations.dashboard.workspace_api import save_pull_platforms
    from plugins.operations.policy import local_day

    save_pull_platforms({"platforms": [SITE]})
    observe(store, ACCOUNT)
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="离线留言", goal="核对网页回复",
                  receive={"reply": True, "dm": False, "follow": False})
    policy["modules"]["dm"] = True
    policy["allowed"]["reply"] = True
    store.configure(policy, version)
    item = dict(id=native, native=native, text="周末开放吗", comment="周末开放吗", tab="")
    page = dict(notification_platform=SITE, platform_identity=ACCOUNT, groups={"reply": [item]})
    _, groups = site_notifications.normalize(page, SITE, ["reply"], "离线站点")
    messages.read_items(store, "reply", ACCOUNT, groups["reply"], auto=False, day=local_day(policy),
                        platform=SITE, site_version=store.policy()[0])
    key = messages.message_id(store.scope["account"], ACCOUNT, SITE + ":reply", groups["reply"][0]["id"])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        review = site_reply.review_for(store, db, messages.lookup(store, db, key))
        site_reply.save(store, db, review, "suggested", text="合成草稿")
    row = messages.detail(store, key, account_view=True)
    site_reply.handle(store, key, dict(operation="site_review", revision=row["revision"],
                                       review=row["site_reply"]["review"], text=REPLY))
    return messages.detail(store, key, account_view=True)


def queue_reply(store, native="original"):
    from plugins.operations import site_reply

    row = reviewed_reply(store, native)
    site_reply.handle(store, row["id"], dict(operation="site_send", revision=row["revision"],
                                            review=row["site_reply"]["review"], confirmed=True))
    return row["id"]


def seed(store):
    from plugins.operations import message_review, messages

    key = queue_reply(store)
    command = claim(store, "site.reply")
    attempt = command["write_attempt"]
    message_review.check_execution(store, command["id"], "web", True, write_attempt=attempt, step="reply")
    store.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True}, write_attempt=attempt)
    stale = check_only(store, messages.detail(store, key, account_view=True))
    observe(store, "other")
    observe(store, ACCOUNT)
    return {"message": key, "stale": stale}


def stage(store, operation, data):
    from plugins.operations import messages

    proof = dict(state="confirmed", verified={"reply": "已核实本人回复编号与正文"},
                 evidence=dict(native="original", author=ACCOUNT, reply_id="response", text=REPLY))
    if operation == "seed":
        data = seed(store)
    elif operation == "upgrade":
        store.acknowledge(data["stale"], "web", proof)
        row = messages.detail(store, data["message"], account_view=True)
        enforce(row["site_delivery"]["state"] == "unknown" and not row["reply"], "旧账号核对结果被当成成功")
        enforce(row["site_delivery"].get("check_expired"), "未说明核对失效")
    elif operation == "rollback":
        row = messages.detail(store, data["message"], account_view=True)
        enforce(row["site_delivery"]["state"] == "unknown" and not row.get("site_reply"), "回退后恢复了发送")
        data["fresh"] = check_only(store, row)
    else:
        store.acknowledge(data["stale"], "web", proof)
        row = messages.detail(store, data["message"], account_view=True)
        enforce(row["site_delivery"]["state"] == "checking", "迟到的回执覆盖了新任务")
        for _ in range(2):
            store.acknowledge(data["fresh"], "web", proof)
        row = messages.detail(store, data["message"], account_view=True)
        enforce(row["site_delivery"]["state"] == "confirmed" and row["reply"] == REPLY, "未核对本人回复")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "许可数量异常")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1,
                "回复扣次错误")
        enforce(db.execute("""SELECT count(*) FROM commands WHERE kind='message_review'
                           AND json_extract(payload,'$.verify_only')=0""").fetchone()[0] == 1, "新增发送指令")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--built-from", required=True)
    parser.add_argument("--legacy-app", type=Path, required=True)
    parser.add_argument("--legacy-from", required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ops-site-readback-") as folder:
        root = Path(folder).resolve()
        env = isolated_profile(root)
        data = {}
        for operation in STAGES:
            legacy = operation in ("seed", "rollback")
            app = args.legacy_app if legacy else args.app
            commit = build_commit(app, args.legacy_from if legacy else args.built_from)
            data = _run(__file__, root, interpreter(app.resolve(strict=True), commit, env), operation, data)
            print(operation, commit[:10], "reply reconciliation verified", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in STAGES:
        folder = Path.cwd().resolve()
        enforce(folder.name.startswith("ops-site-readback-") and Path(os.environ["HERMES_HOME"]).resolve()
                == folder / "home/profile", "仅使用隔离业务")
        sys.addaudithook(offline)
        from plugins.operations import site_delivery, workspaces

        directory = workspaces.Workspaces()
        enforce(directory.root.is_relative_to(folder), "业务越界")
        for module in (workspaces, site_delivery):
            enforce(Path(module.__file__).resolve().is_relative_to(Path(sys.argv[2]).resolve()), "加载了包外模块")
        print(json.dumps(stage(directory.store(), sys.argv[1], json.load(sys.stdin))))
    else:
        main()

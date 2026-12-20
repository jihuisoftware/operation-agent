"""Use real v0.3.0 action admission against a new topic-local editor hold, entirely offline."""

from pathlib import Path
import sqlite3


def action(kind, target):
    if kind == "comment":
        return dict(kind=kind, account_id="synthetic", target="note:" + target, text="演练评论")
    return dict(kind=kind, account_id="synthetic", target=target,
                content=dict(title=target, body="离线演练稿件", asset_ids=[]))


def seed(store):
    version, policy = store.policy()
    policy.update(enabled=True, topic="入口变化", goal="核对旧版执行", account_id="synthetic")
    policy["modules"].update(comments=True, publish=True)
    policy["limits"].update(publish=5, comment=5)
    store.configure(policy, version)


def freeze(store, kind, enforce):
    from plugins.operations import login_status, workspace_broker

    worker = "offline-layout"
    store.claim(worker, busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="synthetic", worker=worker))
    identity = store.reserve_action(action(kind, "original"), store.policy()[0])
    command = workspace_broker.poll(store.workspace, store.scope["account"], worker, False,
                                    read_protocol=2, write_protocol=1)["command"]
    enforce(identity and command["payload"]["kind"] == kind, "未领取指定的测试动作")
    if kind == "publish":
        enforce(store.reserve_action(action(kind, "waiting"), store.policy()[0]), "另一篇独立稿件未排队")
    store.acknowledge(command["id"], worker, {
        "state": "blocked", "error_code": kind.upper() + "_LAYOUT_CHANGED", "error": "页面控件已变化",
        "dispatch_state": "read_only", "submitted": False,
    }, write_attempt=command["write_attempt"])
    enforce(store.blocked(kind, store.policy()[0]), "新版未保存页面变化暂停")


def attempt(store, kind, target):
    try:
        identity = store.reserve_action(action(kind, target), store.policy()[0])
    except (ValueError, sqlite3.IntegrityError) as exc:
        if "暂停" not in str(exc):
            raise
        return False
    return bool(identity)


def rollback(store, kind, enforce):
    if kind == "publish":
        try:
            store.claim("offline-layout")
        except sqlite3.IntegrityError as exc:
            enforce("暂停" in str(exc), "旧客户端因其他原因不能领取")
        else:
            raise RuntimeError("旧版没有在派发前拦截排队稿件")
        with store.connection() as db:
            enforce(db.execute("SELECT count(*) FROM commands WHERE state='queued' AND worker IS NULL").fetchone()[0] == 1,
                    "派发时保留了不完整的领取记录")
    first = attempt(store, kind, "new-target")
    version, policy = store.policy()
    policy["limits"][kind] += 1
    store.configure(policy, version)
    changed = attempt(store, kind, "different-target")
    read = store.enqueue("account", {})
    probe = store.claim("offline-layout")
    enforce(probe and probe["id"] == read and probe["kind"] == "account", "只读账号检查不可用")
    store.acknowledge(read, "offline-layout", {"state": "logged_in", "account_id": "synthetic"})
    print(f"v0.3.0 {kind}: accepted before settings change={first}, after={changed}")
    return not first and not changed


def reopen(store, kind, enforce):
    from plugins.operations.execution import layout_holds

    version = store.policy()[0]
    enforce(store.blocked(kind, version), "回退期间原暂停被解除")
    with store.connection() as db:
        enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "回退期间主题库损坏")
        row, = db.execute("SELECT * FROM actions WHERE state='blocked'").fetchall()
        expected = 2 if kind == "publish" else 1
        enforce(db.execute("SELECT count(*) FROM actions").fetchone()[0] == expected, "旧版留下了额外动作")
        enforce(db.execute("SELECT count(*) FROM commands WHERE kind!='account'").fetchone()[0] == expected,
                "旧版留下了额外命令")
        enforce(not db.execute("SELECT 1 FROM commands WHERE state IN ('queued','running')").fetchone(),
                "回退修改规则后仍有活跃命令")
        enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "出现额外许可")
        hold = layout_holds.review(store, db, row)
    enforce(hold and not hold["pending"] and hold["review"], "新版无法核对原暂停")
    layout_holds.resume(store, row["id"], kind, {"review": hold["review"]})
    enforce(not store.blocked(kind, version), "已核对的暂停没有解除")
    enforce(attempt(store, kind, "after-recovery"), "恢复后无法预留新任务")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "恢复操作生成了许可")
    print(f"current {kind}: hold retained, one new reservation after review, zero permits")


def exercise(stage, workspace, enforce):
    results = []
    for kind in ("comment", "publish"):
        store = workspace(Path.cwd() / ("layout-" + kind)).store()
        if stage == "seed":
            seed(store)
        elif stage == "upgrade":
            freeze(store, kind, enforce)
        elif stage == "rollback":
            results.append(rollback(store, kind, enforce))
        else:
            reopen(store, kind, enforce)
    enforce(all(results), "旧版在暂停期间接受了新的写入任务")

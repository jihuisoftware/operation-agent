"""A verified synthetic publication and independent web and Android share observations."""
from datetime import UTC, datetime
from pathlib import Path
import time
import uuid

NOTE = "a" * 24
ACCOUNT = "fixture"
WORKER = "offline-window"


def poll(store):
    from plugins.operations import workspace_broker
    return workspace_broker.poll(store.workspace, store.scope["account"], WORKER, False,
                                 read_protocol=2, write_protocol=1)["command"]


def publish(store, enforce):
    from plugins.operations import login_status
    from plugins.operations.business_run import permit_submit
    from plugins.operations.content_release import fingerprint
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="测试作品", goal="回读两端计数", account_id=ACCOUNT)
    policy["modules"].update(publish=True, analytics=True)
    version = store.configure(policy, version)
    store.claim(WORKER, busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", worker=WORKER, account_id=ACCOUNT))
    content = dict(id="post", title="离线数据", body="练习正文", asset_ids=[])
    store.put("content", content, "post")
    store.put("content_release", dict(content_id="post", content_revision=fingerprint(content),
              version=version, revision=1, state="scheduled", reviewer="human", account_id=ACCOUNT,
              account_scope=store.scope["account"], publish_at="2020-01-01T00:00:00Z"), "content-release:post")
    identity = store.reserve_action(dict(kind="publish", account_id=ACCOUNT, target="post",
                                    content=content, release_revision=1), version)
    enforce(identity, "未能建立隔离测试作品")
    command = poll(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, command["id"], WORKER, store.scope["run_epoch"], write_attempt=command["write_attempt"])
    result = dict(state="published", note_id=NOTE, url="https://www.xiaohongshu.com/explore/" + NOTE,
                  evidence="离线样例", publication=dict(execution="verified", platform="published", content="matched"))
    store.acknowledge(command["id"], WORKER, result, write_attempt=command["write_attempt"])
    return identity


def seed(store, enforce, receipts):
    from plugins.operations.execution import publication_metrics, phone_metrics
    from plugins.operations.action_details import detail
    identity = publish(store, enforce)
    publication_metrics.request(store, identity, {"note_id": NOTE})
    command = poll(store)
    result = dict(state="measured", note_id=NOTE, account_id=ACCOUNT, observed_at=datetime.now(UTC).isoformat(),
                  counts={"likes": 0, "comments": 27})
    for _ in range(2):
        store.acknowledge(command["id"], WORKER, result, read_attempt=command["read_attempt"])
    for count in (31, 99):
        base = dict(account=store.scope["account"], epoch=store.scope["run_epoch"], note=NOTE,
                    event=str(uuid.uuid4()), device="b" * 64)
        ready = phone_metrics.handle(store, {**base, "action": "prepare"})
        share = dict(**base, action="receive", binding=ready["binding"], counts={"comments": count},
                     observed_ms=None, shared_ms=int(time.time() * 1000), age_ms=0)
        if "review" in ready:
            share["review"] = ready["review"]
        for _ in range(2):
            enforce(phone_metrics.handle(store, share)["state"] == "saved", "分享回放错误")
        if count == 99:
            newest = detail(store, identity)["web_metrics"]["phone_shares"][0]
            phone_metrics.withdraw(store, identity, {"id": newest["id"]})
        if receipts:
            expected = "withdrawn" if count == 99 else "saved"
            result = phone_metrics.handle(store, dict(share, action="receipt"))
            enforce(result == {"state": expected}, "手机分享的只读核对状态有误")


def exercise(stage, workspace, enforce, *, receipts=False):
    if stage == "seed":
        return
    store = workspace(Path.cwd() / "publication-samples").store()
    if stage == "upgrade":
        seed(store, enforce, receipts)
    with store.connection() as db:
        enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "作品采样库损坏")
        row, = db.execute("SELECT id,state FROM actions")
        enforce(row["state"] == "published", "原发布结果被覆盖")
        commands = list(map(tuple, db.execute("SELECT kind,state FROM commands ORDER BY rowid")))
        enforce(commands == [("publish", "done"), ("account", "done")], "读取触发重复派发")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "写许可变化")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1,
                "发布扣次变化")
        enforce(tuple(db.execute("SELECT count(*),count(counts) FROM directory.phone_metric_shares").fetchone())
                == (2, 1), "手机撤回状态丢失")
        enforce(db.execute("SELECT count(*) FROM publication_samples WHERE observed IS NOT NULL").fetchone()[0] == 1,
                "网页读数次数变化")
    if stage == "return":
        from plugins.operations.action_details import detail
        from plugins.operations.execution.publication_metrics import readings
        metrics = detail(store, row["id"])["web_metrics"]
        web, = metrics["samples"]
        phone, = metrics["phone_shares"]
        enforce(web["counts"] == {"comments": 27, "likes": 0}, "网页读数被覆盖")
        enforce(phone["counts"] == {"comments": 31} and phone["observed_at"] is None, "分享读数或时间不符")
        values = readings(store, "2000-01-01", "2099-01-01")
        enforce([item["value"] for item in values] == [0, None, 27], "不同来源被合并或错误补零")
        print("web and phone counts remain 27 and 31, withdrawal preserved, one publication permit")

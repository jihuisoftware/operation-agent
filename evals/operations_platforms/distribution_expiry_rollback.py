"""Cross-version, offline recovery of two synthetic site releases after a web takeover."""
from datetime import datetime

from distribution_sample import seed
from package_upgrade import enforce
from site_expiry_rollback import timeout
from version_steps import replay

BASE = "1b27db4abc60605d1320391c68790d0e1051e793"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active")
POST = "sample"


def records(store):
    from plugins.operations import site_publications

    return {r["site"]: r for r in site_publications.catalog(store, POST)["releases"]}


def change(store, row, action):
    from plugins.operations import site_publications

    site_publications.change(store, POST, dict(action=action, release=row["id"], revision=row["revision"]))


def original(store):
    from tests.plugins.test_operations_scheduled_inboxes import observe
    from tests.plugins.test_operations_site_publications import claim, permit, prepare, schedule

    seed(store)
    store.claim("desk", busy=True, web_protocol=1)
    for platform in ("douyin", "bilibili"):
        observe(store, platform)
    schedule(store, "douyin", "bilibili", auto_check=True)
    first = claim(store)
    prepare(store, first)
    permit(store, first)
    store.acknowledge(first["id"], "web", {"state": "unknown", "submitted": True},
                      write_attempt=first["write_attempt"])
    with store.connection() as db:
        other, = db.execute("SELECT id FROM commands WHERE kind='site_publish' AND state='queued'").fetchall()
    timeout(store, other["id"])
    rows = records(store)
    site = first["payload"]["platform"]
    return {"site": site, "other": next(key for key in rows if key != site), "when": rows[site]["reconcile_at"]}


def upgrade(store, data):
    from plugins.operations import readiness

    unclaimed = records(store)[data["other"]]
    enforce(unclaimed.get("timeout") == "pickup", "领取前超时不可识别")
    change(store, unclaimed, "cancel")
    readiness.takeover(store, "desk", True)
    readiness.takeover(store, "desk", False)
    enforce(records(store)[data["site"]]["state"] == "unknown", "另一站点的原任务被覆盖")


def rollback(store, data):
    from plugins.operations import site_publications

    store.claim("desk", busy=True, web_protocol=1)
    enforce(site_publications.due(store, datetime.fromisoformat(data["when"])), "未复现旧版后台核对")
    with store.connection() as db:
        queued, = db.execute("""SELECT id FROM commands WHERE kind='site_publish' AND state='queued'
                             AND json_extract(payload,'$.reconcile')=1""").fetchall()
        data["old"] = queued["id"]


def resume(store, data):
    from tests.plugins.test_operations_site_publications import claim, report

    enforce(not claim(store), "接管前的自动核对仍可执行")
    enforce(store.command(data["old"])["state"] == "done", "失效的旧任务仍在等待")
    pending = records(store)[data["site"]]
    enforce(not pending.get("reconcile_at") and pending["state"] == "unknown", "过期核对未停止")
    change(store, pending, "check")
    expired = claim(store)
    enforce(expired["intent"] == "site.publication.verify" and not expired.get("write_attempt"), "核对取得写入权")
    timeout(store, expired["id"])
    pending = records(store)[data["site"]]
    enforce(pending.get("timeout") == "check", "读取超时被当成发送")
    change(store, pending, "check")
    fresh = claim(store)
    enforce(fresh["intent"] == "site.publication.verify" and not fresh.get("write_attempt"), "重试取得写入权")
    try:
        store.acknowledge(expired["id"], "web", report(expired))
    except ValueError as error:
        enforce("过期" in str(error), "迟到回执失败原因不符")
    else:
        raise AssertionError("迟到回执覆盖了正在核对的原稿")
    store.acknowledge(fresh["id"], "web", report(fresh))
    final = records(store)[data["site"]]
    enforce(final["state"] == "published" and final["counts"]["views"] == 25, "公开作品未核实")
    enforce(not claim(store), "核实后多出新任务")


def stage(store, operation, data):
    if operation == "original":
        data = original(store)
    else:
        {"upgrade": upgrade, "rollback": rollback, "resume": resume}[operation](store, data)
        enforce(records(store)[data["other"]]["state"] == "cancelled", "已结束的任务被重新激活")
    with store.connection() as db:
        enforce(db.execute("""SELECT count(*) FROM commands WHERE kind='site_publish'
                           AND json_extract(payload,'$.verify_only')=0""").fetchone()[0] == 2, "重复入队")
        enforce(db.execute("SELECT count(*) FROM write_permits WHERE operation='site.publish'").fetchone()[0] == 1,
                "提交许可数量异常")
        enforce(db.execute("SELECT sum(amount) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 2,
                "跨版本核对重复扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-site-expiry-", BASE, "site_publications", STAGES, stage)

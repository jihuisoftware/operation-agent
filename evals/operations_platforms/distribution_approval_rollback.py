"""Read a multi-site approval after legacy workers change the underlying release states."""
from distribution_expiry_rollback import POST, change, records
from distribution_sample import seed
from package_upgrade import enforce
from version_steps import replay

BASE = "311edda1e415a737fadda0eed57ba2f06c85128c"
STAGES = dict(setup="legacy", approve="active", progress="legacy", recover="active", reopen="active")


def setup(store, data):
    from tests.plugins.test_operations_scheduled_inboxes import observe

    seed(store)
    store.claim("desk", busy=True, web_protocol=1)
    for site in ("douyin", "bilibili"):
        observe(store, site)


def approve(store, data):
    from plugins.operations import site_publications as sites
    from tests.plugins.test_operations_distribution_approval import approval, probe

    body = approval(store, "douyin", "bilibili")
    data["query"] = probe(body)
    sites.change(store, POST, body)
    data["ids"] = sorted(row["id"] for row in records(store).values())
    enforce(len(data["ids"]) == 2, "未生成双站批准记录")


def progress(store, data):
    from tests.plugins.test_operations_site_publications import claim, permit, prepare

    command = claim(store)
    enforce("approval_id" not in command["payload"], "回执请求信息进入了网页执行器")
    prepare(store, command)
    permit(store, command)
    store.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True},
                      write_attempt=command["write_attempt"])
    pending, = [row for row in records(store).values() if row["state"] == "queued"]
    change(store, pending, "cancel")


def recover(store, data):
    from plugins.operations import site_approval_receipts
    from tests.plugins.test_operations_distribution_approval import counts

    before = counts(store)
    result = site_approval_receipts.status(store, POST, data["query"])
    enforce(result == dict(state="recorded", releases=data["ids"]), "未找回原批准的全部站点")
    changed = {**data["query"], "auto_check": True}
    enforce(site_approval_receipts.status(store, POST, changed) == {"state": "conflict"}, "误认新增的核对授权")
    enforce({r["state"] for r in records(store).values()} == {"unknown", "cancelled"}, "回执改变了发布状态")
    enforce(counts(store) == before == (2, 2, 2, 2), "本机核对重复创建分发、许可或扣额")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM write_permits WHERE operation='site.publish'").fetchone()[0] == 1,
                "最终发布许可数量有误")


def stage(store, operation, data):
    steps = dict(setup=setup, approve=approve, progress=progress, recover=recover, reopen=recover)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "ops-distribution-approval-", BASE, "site_publications", STAGES, stage)

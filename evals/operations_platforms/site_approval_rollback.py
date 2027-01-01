"""Keep authorized schedules intact and reject open dialogs across plugin upgrades."""
from datetime import UTC, datetime, timedelta

from distribution_sample import seed
from package_upgrade import enforce
from version_steps import replay

BASE = "4ec5f0efa4885cc7806a12d2d447153bfbcdae2b"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active")


def dialog(store, site, at):
    from plugins.operations import site_publications

    page = site_publications.catalog(store, "sample")
    selected = {row["site"]: row["binding"] for row in page["options"] if row["site"] == site}
    enforce(len(selected) == 1, "缺少指定的平台")
    return dict(action="approve", review=page["review"], targets=selected, confirmed=True, at=at)


def reject(store, request):
    from plugins.operations import site_publications

    try:
        site_publications.change(store, "sample", request)
    except ValueError as exc:
        enforce("账号" in str(exc), "分发并非因旧确认而停止")
        return
    raise AssertionError("旧确认可以创建排期")


def stage(store, operation, data):
    from plugins.operations import readiness, site_publications as sites
    from tests.plugins.test_operations_scheduled_inboxes import observe

    if operation == "original":
        _, image = seed(store)
        store.claim("desk", web_protocol=1)
        for site in ("weibo", "douyin"):
            observe(store, site)
        at = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
        queued = sites.change(store, "sample", dialog(store, "weibo", at))
        data.update(saved=queued["releases"], image=image, old=dialog(store, "douyin", at))
    elif operation == "upgrade":
        readiness.takeover(store, "desk", True)
        readiness.takeover(store, "desk", False)
        reject(store, data["old"])
        data["fresh"] = dialog(store, "douyin", data["old"]["at"])
    elif operation == "rollback":
        reject(store, data["fresh"])
    else:
        reject(store, data["old"])
        sites.change(store, "sample", data["fresh"])
        reject(store, data["fresh"])

    rows = sites.catalog(store, "sample")["releases"]
    enforce(len(rows) == (2 if operation == "resume" else 1), "排期数量异常")
    enforce([r for r in rows if r["site"] == "weibo"] == data["saved"], "已批准的排期变化")
    with store.connection() as db:
        media = db.execute("SELECT json_extract(data,'$.asset_ids[0]') FROM objects WHERE kind='content'")
        enforce(media.fetchone()[0] == data["image"], "原图引用丢失")
        enforce(not db.execute("SELECT 1 FROM commands WHERE kind='site_publish'").fetchone(), "提前执行")
        enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "提前授权")
        enforce(not db.execute("SELECT 1 FROM directory.charges WHERE kind='publish'").fetchone(), "提前扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-site-approval-", BASE, "site_publications", STAGES, stage)

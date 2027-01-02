"""Carry adopted platform reviews across old clients that already consume daily metric receipts."""
from package_upgrade import enforce
from version_steps import replay

BASE = "af144980b636d128bd878aa308e87448e7bef982"
STAGES = dict(seed="legacy", upgrade="active", append="legacy", recover="active", reopen="active")


def stage(store, operation, data):
    from plugins.operations import platform_trials
    from plugins.operations.policy import local_day
    from tests.plugins.test_operations_platform_review_updates import previous, records, review, seed

    if operation == "seed":
        key, _ = seed(store)
        data = dict(key=key)
    if operation in ("seed", "append"):
        params = ("c", "00:31", "4") if operation == "seed" else ("d", "00:32", "0")
        token, clock, value = params
        platform_trials.record(store, data["key"], previous.samples.sample(store, token, clock=clock, value=value))
        with store.connection() as db:
            enforce(not db.execute("SELECT 1 FROM metric_review_due").fetchone(), "旧版尚有未消费的日报回执")
        platform, = records(store, "candidate")
        enforce(platform["metric_ids"], "旧版应保留补录前的复盘，供升级复核")
        return dict(data, prior=platform["revision"])

    current, = records(store, "candidate")
    findings = records(store, "experience")
    expected = 1 if operation == "upgrade" else 2
    enforce(not current["metric_ids"] and current["revision"] == data["prior"] + 1, "平台结论漏停或重复停用")
    enforce(len(findings) == expected and all(r["status"] == "adopted" and r.get("unverified_metric")
            and r["revision"] == 3 for r in findings), "原决定丢失或暂停次数不符")
    enforce(len(store.objects("metric")) == expected + 1, "补录读数丢失或重复")
    if operation == "upgrade":
        latest, = [m for m in store.objects("metric") if m["value"] == 4]
        review(store, latest, local_day(store.policy()[1]))
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "恢复平台判断触发了任务、许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-platform-reviews-", BASE, "metric_corrections", STAGES, stage)

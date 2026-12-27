"""Follow a Sunday publication across a goal change, downgrade, and late measurement."""
from datetime import date, timedelta
from unittest.mock import patch

from package_upgrade import enforce
from topic_feedback_rollback import seed
from version_steps import replay

BASE = "6aed044d8b943de4c03861844f7598360f12654c"
PRIOR = dict(name="有效到店", definition="到店核销去重", unit="次", window_hours=48, weekday=5)
CURRENT = dict(name="有效咨询", definition="去重咨询", unit="次", window_hours=24, weekday=7)


def prepare(store, data):
    from plugins.operations import operating_goals
    from tests.plugins.test_operations_publication_measurements import date_publication

    seed(store, data)
    with store.connection() as db:
        data["action"] = db.execute("SELECT id FROM actions WHERE kind='publish'").fetchone()[0]
    today = date.fromisoformat(data["day"])
    last = (today - timedelta(days=today.isoweekday())).isoformat()
    data["sunday"] = last
    date_publication(store, data["action"], last, "18:00")
    epoch = store.scope["run_epoch"]
    with patch.object(operating_goals, "local_day", return_value=last):
        operating_goals.revise(store, dict(revision=0, epoch=epoch, review_metric=PRIOR))
    operating_goals.revise(store, dict(revision=1, epoch=epoch, review_metric=CURRENT))


def upgrade(store, data):
    from plugins.operations.dashboard import content_api, operator_api

    plan = operator_api.overview()
    previous, = plan["measurement_history"]
    enforce(previous["week_end"] == data["sunday"] and previous["pending"] == 1, "周日作品未保留")
    enforce(previous["metric"] == PRIOR and not plan["measurement_reviews"], "发布周和本周被混用")
    data["token"] = plan["snapshot_version"]
    view = content_api.measurements(data["action"])
    enforce(view["publication_week"]["metric"] == PRIOR and "review_metric" not in view, "没有原周口径")
    data["sample"] = dict(key=view["key"], day=data["day"], time="", value=0,
                          **{k: v for k, v in PRIOR.items() if k != "weekday"})


def register(store, data):
    from plugins.operations.dashboard import content_api

    receipt = content_api.record_measurement(data["action"], data["sample"])
    enforce(receipt["state"] == "saved", "旧版未登记读数")


def verify(store, data):
    from plugins.operations import operating_goals
    from plugins.operations.dashboard import content_api, operator_api

    plan = operator_api.overview(since=data["token"])
    enforce(not plan.get("unchanged"), "上周补录没有使清单刷新")
    previous, = plan["measurement_history"]
    item, = previous["items"]
    enforce(previous["pending"] == 0 and item["observed_day"] == data["day"] and item["value"] == 0,
            "补录没有归回原作或零值丢失")
    enforce(not plan["measurement_reviews"] and operating_goals.context(store, data["day"])["review_metric"] == CURRENT,
            "历史口径改变本周安排")
    enforce(content_api.check_measurement(data["action"], data["sample"])["state"] == "recorded", "无法核对原读数")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM objects WHERE kind='metric'").fetchone()[0] == 2, "补录重复")
        enforce(db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1, "增加了网页命令")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "增加了提交许可")
        enforce(not db.execute("SELECT 1 FROM operator_tasks").fetchone(), "改动了任务")


def stage(store, operation, data):
    steps = dict(prepare=prepare, upgrade=upgrade, register=register, verify=verify, reopen=verify)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-measurement-history-", BASE, "operating_goals",
           dict(prepare="legacy", upgrade="active", register="legacy", verify="active", reopen="active"), stage)

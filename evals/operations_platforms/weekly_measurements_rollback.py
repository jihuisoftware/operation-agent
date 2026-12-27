"""An older plugin can record a measurement without leaving this week's checklist stale."""

from package_upgrade import enforce
from publication_measurements_rollback import register, verify
from topic_feedback_rollback import seed
from version_steps import replay

BASE = "4dcff3d9304d85c254b2945692fbd0e194d44d53"
METRIC = dict(name="咨询", definition="去重访客", unit="次", window_hours=48, weekday=1)


def configure(store, data):
    from plugins.operations.dashboard import operator_api

    result = operator_api.objectives(dict(
        revision=0, epoch=store.scope["run_epoch"], week="核对咨询", review_metric=METRIC,
    ))
    data["revision"] = result["revision"]
    plan = operator_api.overview()
    group, = plan["measurement_reviews"]
    enforce(group["pending"] == 1 and group["due"], "24 小时的读数错误匹配了 48 小时目标")
    data["version"] = plan["snapshot_version"]
    enforce(operator_api.overview(since=data["version"]).get("unchanged"), "未更改的复盘重复刷新")


def check_recording(store, data):
    from plugins.operations.dashboard import operator_api, content_api

    plan = operator_api.overview(since=data["version"])
    enforce(not plan.get("unchanged"), "旧版补录被错误缓存")
    group, = plan["measurement_reviews"]
    item, = group["items"]
    enforce(group["recorded"] == 1 and group["pending"] == 0, "复盘未识别旧版登记")
    enforce(item["action_id"] == data["action"] and item["value"] == 7, "归属或读数不符")
    enforce(content_api.measurements(data["action"])["review_metric"] == METRIC, "登记口径未保留")
    operator_api.objectives(dict(
        revision=data["revision"], epoch=store.scope["run_epoch"], week="核对咨询", review_metric=None,
    ))
    verify(store, data)


def audit(store, data):
    from plugins.operations.dashboard import operator_api, content_api

    enforce(not operator_api.overview().get("measurement_reviews"), "撤销的提醒重新启用")
    enforce(not content_api.measurements(data["action"]).get("review_metric"), "撤销的口径仍能套用")
    verify(store, data)


def stage(store, operation, data):
    steps = dict(seed=seed, configure=configure, record=register, check=check_recording, rollback=verify, reopen=audit)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-weekly-measurements-", BASE, "operating_goals",
           dict(seed="legacy", configure="active", record="legacy", check="active", rollback="legacy", reopen="active"),
           stage)

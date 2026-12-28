"""Alternate operator interfaces over the same publication week without running a live service."""
from pathlib import Path

from measurement_history_rollback import CURRENT, PRIOR, prepare
from package_upgrade import enforce
from version_steps import replay

BASE = "203db671c03a2a6abde0be55b2660235c20e31fc"
SECOND = "week-second"


def previous(store, data):
    from plugins.operations.dashboard import operator_api
    from tests.plugins.test_operations_topic_feedback import publish

    prepare(store, data)
    publish(store, SECOND)
    with store.connection() as db:
        db.execute("UPDATE actions SET day=? WHERE id=?", (data["sunday"], SECOND))
    week, = operator_api.overview()["measurement_history"]
    enforce(week["pending"] == 2 and "batch" not in week, "旧版本应提供两条待核对作品")


def preview(store, data):
    from plugins.operations.dashboard import content_api, operator_api

    view = operator_api.overview()
    week, = view["measurement_history"]
    metric = {k: PRIOR[k] for k in ("name", "definition", "unit", "window_hours")}
    data["body"] = dict(target_topic=week["topic_id"], key=week["batch"]["key"], week_start=week["week_start"],
                        items=[dict(action_id=action, value=value, day=data["day"], time="")
                               for action, value in [(data["action"], 0), (SECOND, 7)]])
    data["legacy"] = {action: dict(metric, key=content_api.measurements(action)["key"], value=value,
                                   day=data["day"], time="") for action, value in [(data["action"], 0), (SECOND, 7)]}
    result = operator_api.weekly_measurements("preview", data["body"])
    enforce([item["state"] for item in result["items"]] == ["new", "new"], "升级后口径归属错误")
    data["review"] = result["review"]
    enforce(operator_api.overview(since=view["snapshot_version"]) == {"unchanged": True}, "预览产生副作用")


def legacy_save(store, data):
    from plugins.operations.dashboard import content_api

    original = data["action"]
    response = content_api.record_measurement(original, data["legacy"][original])
    enforce(response["state"] == "saved", "旧版无法登记原作品")


def confirm(store, data):
    from fastapi import HTTPException
    from plugins.operations.dashboard import operator_api

    submit = operator_api.weekly_measurements
    body = data["body"]
    try:
        submit("save", dict(body, review=data["review"]))
    except HTTPException as exc:
        enforce(exc.status_code == 409, "版本变化应要求重新预览")
    else:
        raise AssertionError("沿用旧确认写入了其他作品")
    enforce(submit("check", body)["missing"] == [SECOND], "未识别旧版登记的零值")
    result = submit("preview", body)
    enforce([item["state"] for item in result["items"]] == ["recorded", "new"], "复核未分开相同读数和新增读数")
    data["consent"] = dict(body, review=result["review"])
    # Deliberately discard the receipt and stop the process.
    submit("save", data["consent"])


def older(store, data):
    from plugins.operations.dashboard import content_api, operator_api

    week, = operator_api.overview()["measurement_history"]
    enforce(week["recorded"] == 2 and week["pending"] == 0, "旧版本没有读到批量登记")
    for action, sample in data["legacy"].items():
        result = content_api.check_measurement(action, sample)
        enforce(result["state"] == "recorded", "旧版不能核对新读数")


def finish(store, data):
    from plugins.operations import portable, workspaces
    from plugins.operations.dashboard import operator_api
    from plugins.operations.measurement_batch import handle
    from plugins.operations.writing_drafts import DraftConflict

    enforce(operator_api.weekly_measurements("check", data["body"])["state"] == "recorded", "重启后未找回整批结果")
    plan = operator_api.overview()
    week, = plan["measurement_history"]
    values = {item["action_id"]: item["value"] for item in week["items"]}
    enforce(values == {data["action"]: 0, SECOND: 7} and week["metric"] == PRIOR, "跨周读数或原口径丢失")
    enforce(plan["objectives"]["review_metric"] == CURRENT, "补录改动了本周目标")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM objects WHERE kind='metric'").fetchone()[0] == 3, "读数重复")
        enforce(db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1, "补录产生额外命令")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "补录产生额外网页许可")
        enforce(not db.execute("SELECT 1 FROM operator_tasks UNION ALL SELECT 1 FROM metric_review_due").fetchone(),
                "出现计划任务或未核对的建议")

    archive = Path.cwd() / "metrics.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, archive)
    workspace = workspaces.Workspaces(Path.cwd() / "restored")
    portable.restore(workspace, archive)
    restored = workspace.store(business, store.scope["id"])
    saved = {r["action_id"]: r["value"] for r in restored.objects("metric") if r["name"] == PRIOR["name"]}
    enforce(saved == values, "迁移后零值或归属改变")
    try:
        handle(restored, "save", data["consent"])
    except DraftConflict:
        return
    raise AssertionError("恢复后的业务使用了原工作区确认")


def stage(store, operation, data):
    actions = dict(previous=previous, preview=preview, legacy_save=legacy_save,
                   confirm=confirm, older=older, finish=finish)
    actions[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-measurement-batch-", BASE, "weekly_measurements",
           dict(previous="legacy", preview="active", legacy_save="legacy",
                confirm="active", older="legacy", finish="active"), stage)

"""Check a tied public measurement, a stale preflight and a fresh reading across six processes."""
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from measurement_history_rollback import PRIOR, prepare
from package_upgrade import enforce
from version_steps import replay

BASE = "860ae6340ac2a43d36eb18fbf2d9b7c1a11389ab"


def imported(store, data, key, count, utc=False):
    from plugins.operations import service
    from tests.plugins.test_operations_write_attempts import NOTE

    stamp = datetime.fromisoformat(data["sunday"] + "T19:00").replace(tzinfo=ZoneInfo(store.policy()[1]["timezone"]))
    if utc:
        stamp = stamp.astimezone(UTC)
    metric = {k: PRIOR[k] for k in ("name", "definition", "unit", "window_hours")}
    service.add_record(store, "metric", dict(
        metric, id="private-row-" + key, day=data["sunday"], observed_at=stamp.isoformat(), value=count,
        platform="xiaohongshu", account_id="me", content_id="approved", publication_id=NOTE,
        source="原始备注仅在导入记录", surface="app" if utc else "web",
    ))


def group():
    from plugins.operations.dashboard import operator_api

    week, = operator_api.overview()["measurement_history"]
    return week


def previous(store, data):
    prepare(store, data)
    imported(store, data, "zero", 0)
    imported(store, data, "other", 3, utc=True)
    week = group()
    enforce("evidence_key" not in week and week["items"][0]["state"] == "conflict", "旧版冲突初始状态有误")


def preview(store, data):
    from plugins.operations.dashboard import operator_api

    week = group()
    call = operator_api.weekly_measurements
    scope = dict(target_topic=week["topic_id"], week_start=week["week_start"])
    data["lookup"] = dict(scope, key=week["evidence_key"], action_id=data["action"], page=1)
    evidence = call("evidence", data["lookup"])
    enforce(evidence["total"] == 2 and evidence["current"]["state"] == "conflict", "冲突读数没有归集")
    enforce(all(row["conflict"] and row["current"] for row in evidence["items"]), "等价时刻没有归并")
    enforce(all(text not in str(evidence) for text in ("private-row", "原始备注", "account_id", "approved")),
            "明细带出了原始导入信息")
    item = dict(action_id=data["action"], day=data["sunday"], time="19:15", value=6)
    data["body"] = dict(scope, key=week["batch"]["key"], items=[item], after=evidence["snapshot"])
    data["review"] = call("preview", data["body"])["review"]


def concurrent_import(store, data):
    imported(store, data, "concurrent", 9)
    enforce(group()["items"][0]["state"] == "conflict", "旧版误选冲突读数")


def confirm(store, data):
    from fastapi import HTTPException
    from plugins.operations.dashboard import operator_api

    call = operator_api.weekly_measurements
    try:
        call("save", dict(data["body"], review=data["review"]))
    except HTTPException as exc:
        enforce(exc.status_code == 409, "旧确认应失效")
    else:
        raise AssertionError("预览后的同刻导入没有使旧确认失效")
    updated = call("evidence", data["lookup"])
    enforce(updated["total"] == 3 and updated["snapshot"] != data["body"]["after"], "没有检测到旧版补录")
    data["body"]["after"] = updated["snapshot"]
    result = call("preview", data["body"])
    # Discard the response as if the application exited just after COMMIT.
    call("save", dict(data["body"], review=result["review"]))


def older(store, data):
    from plugins.operations.dashboard import content_api

    row, = group()["items"]
    enforce(row["state"] == "recorded" and row["value"] == 6, "旧版没有采用较新的采样")
    original = content_api.measurements(data["action"])
    metric = next(r for r in original["items"] if r["name"] == PRIOR["name"])
    enforce(metric["value"] == 6 and "evidence_key" not in metric, "旧版单篇读数不兼容")


def restart(store, data):
    from plugins.operations import portable, workspaces
    from plugins.operations.dashboard import content_api, operator_api

    call = operator_api.weekly_measurements
    enforce(call("check", data["body"])["state"] == "recorded", "没有查回提交结果")
    evidence = call("evidence", data["lookup"])
    view = content_api.measurements(data["action"])
    metric = next(r for r in view["items"] if r["name"] == PRIOR["name"])
    direct = content_api.reading_evidence(data["action"], dict(key=view["key"], criterion=metric["evidence_key"], page=1))
    enforce(evidence["items"] == direct["items"] and direct["total"] == 4, "两个入口的明细不一致")
    latest, *old = evidence["items"]
    enforce(latest["current"] and latest["source"] == "registration" and latest["value"] == 6, "补录身份错误")
    enforce(all(item["conflict"] and not item["current"] for item in old), "旧冲突已丢失")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1, "额外产生了命令")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "额外产生了许可")
        enforce(not db.execute("SELECT 1 FROM operator_tasks UNION ALL SELECT 1 FROM metric_review_due").fetchone(),
                "生成了任务或留下待处理的更正")

    archive = Path.cwd() / "observations.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, archive)
    fresh = workspaces.Workspaces(Path.cwd() / "restored")
    portable.restore(fresh, archive)
    restored = fresh.store(business, store.scope["id"])
    values = sorted(r["value"] for r in restored.objects("metric") if r["name"] == PRIOR["name"])
    enforce(values == [0, 3, 6, 9], "迁移未保留原始冲突和较新采样")
    with restored.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "迁移携带了原发布动作或许可")


def stage(store, operation, data):
    steps = dict(previous=previous, preview=preview, concurrent_import=concurrent_import,
                 confirm=confirm, older=older, restart=restart)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-measurement-evidence-", BASE, "weekly_measurements",
           dict(previous="legacy", preview="active", concurrent_import="legacy",
                confirm="active", older="legacy", restart="active"), stage)

"""Versioned business direction. Decisions are pinned when the task is registered."""

from contextlib import nullcontext
from datetime import date
import json

from .business_run import active
from .operator_memory import save
from .policy import local_day, now_iso

FIELDS = (
    "quarter",
    "month",
    "week",
    "experiment",
    "measure",
    "stop",
    "voice",
    "colors",
    "typography",
    "composition",
    "avoid",
    "platform_style",
)
KEY = "operating-goals"


def read(db, business):
    record = db.execute(
        "SELECT data FROM resources WHERE business_id=? AND kind='operator_setting' AND id=?",
        (business, KEY),
    ).fetchone()
    return json.loads(record[0]) if record else dict(revision=0)


def historical_review(db, business, start, end):
    """Use the last confirmed version of this week, including explicit removal."""
    row = db.execute(
        """SELECT data FROM directory.resources WHERE business_id=? AND kind='direction_history'
           AND json_extract(data,'$.day') BETWEEN ? AND ?
           ORDER BY json_extract(data,'$.revision') DESC, created DESC LIMIT 1""",
        (business, start, end),
    ).fetchone()
    if not row:
        return None
    goal = json.loads(row[0])
    if goal.get("review_metric"):
        return {"week_start": start, "week_end": end, "revision": goal["revision"],
                "metric": _review_metric(goal["review_metric"])}


def _review_metric(value):
    from .metric_basis import duration

    fields = ("name", "definition", "unit")
    if not isinstance(value, dict) or set(value) != {*fields, "weekday", "window_hours"}:
        raise ValueError("请填写完整的本周复盘指标")
    if not all(isinstance(value[k], str) and len(value[k]) <= 200 for k in fields):
        raise ValueError("指标名称、口径和单位每项限 200 字")
    metric = {k: value[k].strip() for k in fields}
    if not metric["name"] or not metric["definition"]:
        raise ValueError("请填写复盘指标名称和统计口径")
    if type(value["weekday"]) is not int or not 1 <= value["weekday"] <= 7:
        raise ValueError("请选择本周开始提醒的日期")
    if type(value["window_hours"]) is not int:
        raise ValueError("请填写正整数观察时长")
    return dict(metric, weekday=value["weekday"], window_hours=duration(value["window_hours"]))


def revise(store, body):
    day = local_day(store.policy()[1])
    values = {k: body.get(k, "") for k in FIELDS}
    if not all(isinstance(v, str) and len(v) <= 240 for v in values.values()):
        raise ValueError("每项目标或偏好限 240 字")
    business = store.scope["business_id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        old = read(db, business)
        if (
            not active(store, db)
            or body.get("epoch") != store.scope["run_epoch"]
            or body.get("revision") != old["revision"]
        ):
            raise ValueError("业务或目标已更新，请刷新后核对修改")
        row = {k: v.strip() for k, v in values.items()}
        if body.get("review_metric") is not None:
            row["review_metric"] = _review_metric(body["review_metric"])
        row.update(id=KEY, revision=old["revision"] + 1, day=day, created=now_iso())
        save(db, business, "operator_setting", row)
        save(db, business, "direction_history", {**row, "id": str(row["revision"])})
        return row


def effective(row, day):
    if not row.get("revision"):
        return {}
    start, now = date.fromisoformat(row["day"]), date.fromisoformat(day)
    fields = list(FIELDS[6:])
    if start.year == now.year and (start.month - 1) // 3 == (now.month - 1) // 3:
        fields.append("quarter")
    if start.replace(day=1) == now.replace(day=1):
        fields.append("month")
    if start.isocalendar()[:2] == now.isocalendar()[:2]:
        fields.extend(FIELDS[2:6])
        fields.append("review_metric")
    return {"revision": row["revision"], **{k: row[k] for k in fields if row.get(k)}}


def context(store, day, *, db=None):
    if not store.workspace:
        return {}
    with store.connection() if db is None else nullcontext(db) as connection:
        task = getattr(store, "plan_task_id", None)
        if task:
            target = connection.execute(
                "SELECT data FROM operator_targets WHERE task_id=?", (task,)
            ).fetchone()
            if target:
                return json.loads(target[0]).get("objectives", {})
        return effective(read(connection, store.scope["business_id"]), day)

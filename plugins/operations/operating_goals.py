"""Versioned business direction. Decisions are pinned when the task is registered."""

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
    return {"revision": row["revision"], **{k: row[k] for k in fields if row.get(k)}}


def context(store, day):
    if not store.workspace:
        return {}
    with store.connection() as db:
        task = getattr(store, "plan_task_id", None)
        if task:
            target = db.execute(
                "SELECT data FROM operator_targets WHERE task_id=?", (task,)
            ).fetchone()
            if target:
                return json.loads(target[0]).get("objectives", {})
        return effective(read(db, store.scope["business_id"]), day)

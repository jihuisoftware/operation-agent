"""Attach a one-day experiment only to an untouched card and undo only that assignment."""
import json

from .operator_decisions import history
from .policy import now_iso

LOCKED = "试验已开始、任务已变化或业务轮次已切换，不能撤回原安排"
# Both a platform trial and a one-off experiment must honor an operator's
# decision, including an explicit approval or undo with an empty instruction.
HUMAN_CHOICE = """EXISTS(SELECT 1 FROM events e WHERE e.kind='operator_plan_change'
    AND json_extract(e.data,'$.day')=t.day AND json_extract(e.data,'$.task_id')=t.id
    AND json_extract(e.data,'$.actor')='operator')"""


def _task(db, business, day, epoch):
    return db.execute(f"""SELECT id,reason,revision FROM operator_tasks t
        WHERE day=? AND epoch=? AND state='ready' AND stage IN ('topics','content','trial')
        AND policy_version=(SELECT version FROM settings WHERE id=1)
        AND NOT {HUMAN_CHOICE}
        AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.day=t.day AND r.stage=t.stage AND r.slot=t.slot)
        AND NOT EXISTS (SELECT 1 FROM directory.resources x WHERE x.kind='experience'
                        AND x.business_id=? AND json_extract(x.data,'$.trial_task_id')=t.id)
        ORDER BY CASE stage WHEN 'content' THEN 0 WHEN 'trial' THEN 1 ELSE 2 END,rowid LIMIT 1""",
        (day, epoch, business)).fetchone()


def attach(store, db, day, epoch, *, key=None):
    from .learning import account_scope
    from .operator_memory import save

    business = store.scope["business_id"]
    experiments = db.execute("""SELECT data FROM directory.resources WHERE business_id=? AND kind='experience'
        AND json_extract(data,'$.trial_day')=? AND json_extract(data,'$.topic_id')=?
        AND json_extract(data,'$.trial_epoch')=? AND json_extract(data,'$.trial_task_id') IS NULL
        AND json_extract(data,'$.status')='observing' AND json_type(data,'$.experiment')='object'
        AND coalesce(json_extract(data,'$.unverified_metric'),0)=0
        AND (? IS NULL OR id=?) ORDER BY created,id""",
        (business, day, store.scope["id"], epoch, key, key))
    for raw, in experiments:
        row = json.loads(raw)
        if account_scope.matches(row, account_scope.current(db, store.scope, row.get("platform"))):
            break
    else:
        return
    task = _task(db, business, day, epoch)
    if not task:
        return
    row.update(trial_task_id=task["id"], revision=row["revision"] + 1)
    save(db, business, "experience", row)
    _reason(store, db, task, row, "trial", "验证运营经验：" + row["statement"])


def _reason(store, db, task, row, action, reason):
    db.execute("UPDATE operator_tasks SET reason=?,revision=revision+1,updated=? WHERE id=?",
               (reason, now_iso(), task["id"]))
    store.write_event(db, "operator_plan_change", {
        "task_id": task["id"], "day": row["trial_day"], "actor": "operator", "action": action,
        "experience_id": row["id"], "previous_reason": task["reason"], "reason": reason,
        "state": "ready", "revision": task["revision"] + 1,
    })


def _original(row, task, changes):
    if not task or task["state"] != "ready" or task["run_id"] or not changes:
        return None
    change = changes[0]
    if (change.get("action") != "trial" or change.get("actor") != "operator"
            or change.get("experience_id") != row["id"] or change.get("revision") != task["revision"]
            or change.get("reason") != task["reason"]):
        return None
    return change.get("previous_reason")


def annotate(experiences, tasks, dates, epoch):
    index = {(task["topic_id"], task["id"]): task for task in tasks}
    for row in experiences:
        if not row.get("trial_day") or row["trial_day"] != dates.get(row["topic_id"]):
            continue
        task = index.get((row["topic_id"], row.get("trial_task_id")))
        state = "locked"
        if row.get("trial_epoch") == epoch and row["status"] == "observing":
            if not row.get("trial_task_id"):
                state = "waiting"
            elif task and _original(row, task, task["changes"]) is not None:
                state = "assigned"
        row["trial_state"] = state


def cancel(store, db, row, body, day):
    if (set(body) != {"epoch", "action", "revision"} or type(body["epoch"]) is not int
            or type(body["revision"]) is not int or row.get("trial_day") != day
            or row.get("trial_epoch") != body["epoch"] or row.get("status") != "observing"
            or not row.get("experiment")):
        raise ValueError(LOCKED)
    key = row.get("trial_task_id")
    if key:
        task = db.execute("""SELECT t.*,r.id AS run_id FROM operator_tasks t LEFT JOIN runs r
            ON r.day=t.day AND r.stage=t.stage AND r.slot=t.slot
            WHERE t.id=? AND t.day=? AND t.epoch=? AND t.policy_version=(SELECT version FROM settings WHERE id=1)""",
            (key, day, body["epoch"])).fetchone()
        original = _original(row, task, history(db, day)[key])
        if original is None:
            raise ValueError(LOCKED)
        _reason(store, db, task, row, "cancel_trial", original)
    # A cancellation never re-enables an earlier authorization or revives old findings.
    for field in ("trial_task_id", "trial_day", "trial_epoch", "experiment", "review_on", "guidance"):
        row.pop(field, None)
    return row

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


def _tasks(db, scope, day, epoch):
    return db.execute(f"""SELECT t.id,t.reason,t.revision,t.stage,
        json_extract(o.data,'$.accounts') AS accounts,
        json_extract(p.data,'$.platform') AS site,json_extract(p.data,'$.account') AS author
        FROM operator_tasks t LEFT JOIN operator_targets o ON o.task_id=t.id
        LEFT JOIN directory.resources p ON t.stage='trial' AND p.business_id=? AND p.kind='candidate'
            AND p.id=substr(t.slot,length('operator:trial:')+1)
            AND json_extract(p.data,'$.topic_id')=? AND json_extract(p.data,'$.status')='trial'
            AND coalesce(json_extract(p.data,'$.awaiting_renewal'),0)=0
            AND json_extract(p.data,'$.review_on')>t.day
        WHERE t.day=? AND t.epoch=? AND t.state='ready' AND t.stage IN ('topics','content','trial')
        AND t.policy_version=(SELECT version FROM settings WHERE id=1)
        AND NOT {HUMAN_CHOICE}
        AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.day=t.day AND r.stage=t.stage AND r.slot=t.slot)
        AND NOT EXISTS (SELECT 1 FROM directory.resources x WHERE x.kind='experience'
                        AND x.business_id=? AND json_extract(x.data,'$.trial_task_id')=t.id)
        ORDER BY CASE t.stage WHEN 'content' THEN 0 WHEN 'trial' THEN 1 ELSE 2 END,t.rowid""",
        (scope["business_id"], scope["id"], day, epoch, scope["business_id"])).fetchall()


def _matches_target(platform, owner, targets):
    if not platform:
        return owner is None
    return platform in targets and (owner is None or bool(owner and targets[platform] == owner))


def _suitable(task, platform, owner, logins):
    targets = json.loads(task["accounts"] or "{}")
    if task["stage"] == "trial":
        site, author = task["site"], task["author"]
        if not site or not author or targets.get(site) != author:
            return False
        if author != "人工发布" and logins.get(site) != author:
            return False
    return _matches_target(platform, owner, targets) and (owner is None or owner == logins.get(platform))


def attach(store, db, day, epoch, *, key=None):
    from .learning import account_scope
    from .operator_memory import save

    scope = store.scope
    business = scope["business_id"]
    experiments = db.execute("""SELECT data FROM directory.resources WHERE business_id=? AND kind='experience'
        AND json_extract(data,'$.trial_day')=? AND json_extract(data,'$.topic_id')=?
        AND json_extract(data,'$.trial_epoch')=? AND json_extract(data,'$.trial_task_id') IS NULL
        AND json_extract(data,'$.status')='observing' AND json_type(data,'$.experiment')='object'
        AND coalesce(json_extract(data,'$.unverified_metric'),0)=0
        AND (? IS NULL OR id=?) ORDER BY created,id""",
        (business, day, scope["id"], epoch, key, key)).fetchall()
    if not experiments:
        return
    tasks = _tasks(db, scope, day, epoch)
    logins = {site: user for site, (slot, user) in account_scope.confirmed(db, business).items()
              if slot == scope["account"]}
    # Reserve matching slots for platform-specific work before placing a
    # general experiment that can also run on a neutral topic-selection task.
    waiting = [json.loads(raw) for raw, in experiments]
    for row in sorted(waiting, key=lambda item: not item.get("platform")):
        owner = account_scope.owner(row)
        task = next((t for t in tasks if _suitable(t, row.get("platform"), owner, logins)), None)
        if not task:
            continue
        tasks.remove(task)
        row.update(trial_task_id=task["id"], revision=row["revision"] + 1)
        save(db, business, "experience", row)
        _reason(store, db, task, row, "trial", "验证运营经验：" + row["statement"])
        if not tasks:
            break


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
    from .learning.account_scope import owner

    index = {(task["topic_id"], task["id"]): task for task in tasks}
    for row in experiences:
        if not row.get("trial_day") or row["trial_day"] != dates.get(row["topic_id"]):
            continue
        task = index.get((row["topic_id"], row.get("trial_task_id")))
        if task:
            row["trial_target"] = " · ".join(filter(None, [task.get("platform"), task["label"]]))
            row["trial_mismatch"] = not _matches_target(row.get("platform"), owner(row), task.get("accounts", {}))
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

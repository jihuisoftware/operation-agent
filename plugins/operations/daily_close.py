"""Recover only the missing daily report. Never restart the work described by it."""
from datetime import UTC, datetime
import json
import time
from zoneinfo import ZoneInfo

from . import assistant_flow
from .business_run import active
from .policy import now_iso, stored_policy
from .store import encoded

CLOSE = "daily:close"
RETRY = CLOSE + ":retry:"

# An empty date is not a missed plan. Skip finished snapshots and whole-plan
# reruns before checking the workflow pinned to each individual operating day.
GAPS = """SELECT json_extract(p.data,'$.day') day,r.id,r.version,r.state,r.slot
          FROM objects p LEFT JOIN runs r ON r.rowid=(
              SELECT rowid FROM runs WHERE day=json_extract(p.data,'$.day') AND stage='report'
                AND (slot='daily:close' OR slot GLOB 'daily:close:retry:*') ORDER BY rowid DESC LIMIT 1)
          WHERE p.kind='daily_plan' AND p.id='daily-plan:'||json_extract(p.data,'$.day')
            AND coalesce(json_extract(p.data,'$.report_enabled'),1)=1
            AND NOT EXISTS (SELECT 1 FROM objects WHERE kind='report' AND id='report:'||json_extract(p.data,'$.day'))
            AND NOT EXISTS (SELECT 1 FROM plan_reruns WHERE day=json_extract(p.data,'$.day') AND state!='expired')
            AND (r.id IS NULL OR r.state IN ('failed','interrupted'))"""


def _flow(db, day):
    batch = "day:" + day
    _, nodes = assistant_flow.definition(db, day, batch)
    if nodes is None:
        return "ready"
    if not any(n["id"] == "report" for n in nodes):
        return "disabled"
    allowed = assistant_flow.eligible_nodes(db, day, batch, nodes)
    return "ready" if any(n["id"] == "report" for n in allowed) else "dependency"


def _status(db, row, version, epoch):
    day = row["day"]
    flow = _flow(db, day)
    if flow != "ready":
        return flow
    if epoch is not None and db.execute(
        """SELECT 1 FROM operator_tasks WHERE epoch=? AND day=? AND stage='report'
           AND (slot='daily:close' OR slot GLOB 'daily:close:retry:*') AND state!='ready'""",
        (epoch, day),
    ).fetchone():
        return "held"
    if not row["id"]:
        return "ready"
    if row["slot"] == CLOSE and row["version"] == version and not _previous_epoch(db, row, epoch):
        return "automatic"
    approved = db.execute(
        """SELECT 1 FROM objects WHERE kind='report_retry' AND id=?
           AND json_extract(data,'$.version')=? AND json_extract(data,'$.epoch') IS ?""",
        (_request_id(row, version, epoch), version, epoch),
    ).fetchone()
    return "requested" if approved else "review"


def _previous_epoch(db, row, epoch):
    if epoch is None:
        return False
    owner = db.execute("""SELECT epoch FROM operator_tasks WHERE day=? AND stage='report'
                        AND slot=? ORDER BY rowid DESC LIMIT 1""", (row["day"], row["slot"])).fetchone()
    return owner is not None and owner[0] != epoch


def _request_id(row, version, epoch):
    return f"report-retry:{row['id']}:{version}:{epoch}"


def _due(db, policy, local, *, day=None):
    today = local.date().isoformat()
    operator = "<=" if local.strftime("%H:%M") >= policy["work_end"] else "<"
    sql = GAPS + f" AND json_extract(p.data,'$.day'){operator}?"
    if day:
        return db.execute(sql + " AND p.id=?", (today, "daily-plan:" + day))
    return db.execute(sql + " ORDER BY p.id", (today,))


def _slot(row):
    return RETRY + row["id"] if row["id"] else CLOSE


def next_slot(store, policy, local):
    epoch = store.scope["run_epoch"] if store.workspace else None
    with store.connection() as db:
        db.execute("BEGIN")
        version, = db.execute("SELECT version FROM settings WHERE id=1").fetchone()
        for row in _due(db, policy, local):
            if _status(db, row, version, epoch) in ("ready", "automatic", "requested"):
                return row["day"], "report", _slot(row)
    return None


def _settings(store, db, now):
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    local = now.astimezone(ZoneInfo(policy["timezone"]))
    epoch = store.scope["run_epoch"] if store.workspace else None
    return version, policy, local, epoch


def _enabled(store, db, policy):
    return policy["enabled"] and not policy["paused"] and policy["modules"]["report"] and active(store, db)


def can_retry(store, db, day, slot, version):
    current, policy, local, epoch = _settings(store, db, getattr(store, "execution_now", None) or datetime.now(UTC))
    if version != current or not _enabled(store, db, policy):
        return False
    row = _due(db, policy, local, day=day).fetchone()
    return bool(row and slot == _slot(row) and _status(db, row, current, epoch) in ("automatic", "requested"))


def _ticket(store, row, version, epoch):
    from .operator_memory import identity
    return identity("daily-close", str(store.workspace.root), store.scope["business_id"], store.scope["id"],
                    row["day"], _request_id(row, version, epoch))


def _waiting(store, db, policy):
    from .model_budget_ledger import budget_days, TokenBudgetReached

    if not _enabled(store, db, policy):
        return "paused"
    try:
        budget_days(store, db, policy, enforce=True)
    except TokenBudgetReached:
        return "budget"
    return None


def pending(store, db, now):
    version, policy, local, epoch = _settings(store, db, now)
    rows = _due(db, policy, local)
    waiting = None
    for row in rows:
        state = _status(db, row, version, epoch)
        if state in ("disabled", "held"):
            continue
        if waiting is None:
            waiting = _waiting(store, db, policy) or ""
        if state != "dependency" and waiting:
            state = waiting
        entry = {"day": row["day"], "state": state, "last": row["state"]}
        if row["id"]:
            entry["attempts"] = _attempts(db, row["day"])
        if state == "review" and store.workspace:
            entry["ticket"] = _ticket(store, row, version, epoch)
        yield entry


def summary(store, db, now):
    days = [row["day"] for row in pending(store, db, now)]
    return {"count": len(days), "oldest_day": days[0] if days else None}


def request(store, body):
    error = "日报、计划或业务已变化，请刷新后核对"
    if set(body) != {"day", "ticket"} or not isinstance(body["day"], str) or not body["day"]:
        raise ValueError(error)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        version, policy, local, epoch = _settings(store, db, datetime.now(UTC))
        row = _due(db, policy, local, day=body["day"]).fetchone()
        if (not row or not store.workspace or _waiting(store, db, policy)
                or _status(db, row, version, epoch) != "review"
                or body["ticket"] != _ticket(store, row, version, epoch)):
            raise ValueError(error)
        data = {"day": row["day"], "previous": row["id"], "version": version, "epoch": epoch}
        db.execute("INSERT INTO objects VALUES (?,'report_retry',?,?)",
                   (_request_id(row, version, epoch), encoded(data), now_iso()))
        store.write_event(db, "report_retry_requested", data)
    return {"day": row["day"], "state": "requested"}


def check_owner(store, db, identity, data):
    if not store.current_run_id or identity != "report:" + data["day"]:
        return
    run = db.execute("""SELECT state,version FROM runs WHERE id=? AND day=? AND stage='report'
                      AND (slot='daily:close' OR slot GLOB 'daily:close:retry:*')""",
                     (store.current_run_id, data["day"])).fetchone()
    if not run:
        return
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    if run["state"] != "running" or run["version"] != version or not _enabled(store, db, stored_policy(json.loads(raw))):
        raise ValueError("日结任务或运营规则已变化，停止原任务")
    if store.lease_token and not db.execute(
        "SELECT 1 FROM leases WHERE id='account' AND token=? AND expires>?", (store.lease_token, time.time())
    ).fetchone():
        raise ValueError("日结任务已失去执行权")


def receipt(db, record):
    if not record.get("run_id") or record["id"] != "report:" + record["day"]:
        return None
    row = db.execute("""SELECT slot FROM runs WHERE id=? AND day=? AND stage='report' AND state='completed'
                      AND (slot='daily:close' OR slot GLOB 'daily:close:retry:*')""",
                     (record["run_id"], record["day"])).fetchone()
    if not row:
        return None
    if db.execute("""SELECT 1 FROM events WHERE kind='report_reconciled'
                  AND json_extract(data,'$.run_id')=?""", (record["run_id"],)).fetchone():
        mode = "verified"
    elif row["slot"].startswith(RETRY):
        prior = row["slot"].removeprefix(RETRY)
        requested = db.execute("""SELECT 1 FROM objects WHERE kind='report_retry'
            AND json_extract(data,'$.previous')=?""", (prior,)).fetchone()
        mode = "requested" if requested else "automatic"
    elif record.get("delayed"):
        mode = "delayed"
    else:
        return None
    return {"mode": mode, "attempts": _attempts(db, record["day"])}


def _attempts(db, day):
    return db.execute("""SELECT count(*) FROM runs WHERE day=? AND stage='report'
                      AND (slot='daily:close' OR slot GLOB 'daily:close:retry:*')""", (day,)).fetchone()[0]


def reconcile(store, db, identity=None):
    # An expired process may have committed the exact snapshot before exiting.
    # Its existence alone is insufficient when the run ID does not match.
    rows = db.execute("""SELECT r.id,r.day,o.id FROM runs r JOIN objects o ON o.id='report:'||r.day
        WHERE r.state='running' AND r.stage='report' AND (r.slot='daily:close' OR r.slot GLOB 'daily:close:retry:*')
          AND o.kind='report' AND json_extract(o.data,'$.day')=r.day AND json_extract(o.data,'$.run_id')=r.id
          AND json_extract(o.data,'$.manual_run_id') IS NULL AND json_extract(o.data,'$.debug_id') IS NULL
          AND json_extract(o.data,'$.phase')='completed' AND (? IS NULL OR r.id=?)""", (identity, identity)).fetchall()
    for run_id, day, report_id in rows:
        db.execute("UPDATE runs SET state='completed',ended=?,detail='恢复时已核对原日报' WHERE id=?",
                   (now_iso(), run_id))
        store.write_event(db, "report_reconciled", {"day": day, "run_id": run_id, "report_id": report_id})
    return bool(rows)

"""Scheduled XHS releases by local due day, including those with no action or command."""
from collections import Counter
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from ..business_run import active
from ..store_reads import worker_status
from ..web_control import account_state, scope_account


def _action(source):
    # Moving a slot for lack of capacity may retain its revision. Freeze any link at
    # replacement time so tomorrow's action cannot retrospectively satisfy today.
    return f"""(SELECT a.id FROM actions a WHERE a.kind='publish'
      AND json_extract(a.data,'$.content.id')=json_extract({source},'$.content_id')
      AND coalesce(json_extract(a.data,'$.release_revision'),json_extract(a.data,'$.human_review'))
          =json_extract({source},'$.revision')
      AND json_extract(a.data,'$.account_id')=json_extract({source},'$.account_id')
      AND coalesce(json_extract(a.data,'$.platform'),'xiaohongshu')='xiaohongshu'
      ORDER BY a.rowid DESC LIMIT 1)"""


def _archive(reason):
    return f"""INSERT OR IGNORE INTO retired_publications(content,revision,due,reason,action_id)
      SELECT json_extract(OLD.data,'$.content_id'),json_extract(OLD.data,'$.revision'),
             json_extract(OLD.data,'$.publish_at'),
             CASE WHEN json_extract(OLD.data,'$.consent_withdrawn_at') IS NOT NULL THEN 'safety'
                  ELSE {reason} END,{_action("OLD.data")}
      WHERE json_extract(OLD.data,'$.state') IN ('scheduled','paused','needs_attention','published')
        AND coalesce(julianday(json_extract(OLD.data,'$.consent_withdrawn_at')),julianday('now'))
            >= julianday(json_extract(OLD.data,'$.publish_at'))
        AND julianday(json_extract(OLD.data,'$.publish_at')) <= julianday('now');"""


_CHANGE = """CASE json_extract(NEW.data,'$.state')
    WHEN 'awaiting_verification' THEN 'safety'
    WHEN 'waiting_slot' THEN 'capacity'
    WHEN 'scheduled' THEN 'rescheduled'
    ELSE 'cancelled' END"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS retired_publications(
 content TEXT NOT NULL, revision INTEGER NOT NULL, due TEXT NOT NULL, reason TEXT NOT NULL,
 action_id TEXT, PRIMARY KEY(content,revision,due));
CREATE INDEX IF NOT EXISTS retired_publications_due ON retired_publications(julianday(due));
CREATE INDEX IF NOT EXISTS current_publications_due ON objects(julianday(json_extract(data,'$.publish_at')))
 WHERE kind='content_release';
CREATE TRIGGER IF NOT EXISTS retire_publication_update AFTER UPDATE OF data ON objects
WHEN OLD.kind='content_release' AND (
 json_extract(OLD.data,'$.revision') IS NOT json_extract(NEW.data,'$.revision') OR
 json_extract(OLD.data,'$.publish_at') IS NOT json_extract(NEW.data,'$.publish_at') OR
 json_extract(NEW.data,'$.state')='cancelled') BEGIN
 {_archive(_CHANGE)}
END;
CREATE TRIGGER IF NOT EXISTS retire_publication_delete AFTER DELETE ON objects
WHEN OLD.kind='content_release' BEGIN
 {_archive("'cancelled'")}
END;
"""

FIELDS = ("total", "admitted", "not_admitted", "confirmed", "blocked", "safety", "takeover",
          "cancelled", "rescheduled", "capacity", "offline", "waiting", "queued", "executing",
          "unknown", "submitted", "failed", "content_pending", "not_found", "missing")
SAFETY_CODES = {"AUTH_REQUIRED", "VERIFICATION_REQUIRED", "ACCOUNT_CHANGED"}
TAKEOVER_CODES = {"PHONE_TAKEOVER", "CONTROL_PAUSED"}


def _slots(db, day, now, zone):
    # UTC +/- one day bounds the candidates, including at DST transitions.
    query = f"""SELECT content,revision,due,reason,action_id,NULL AS version,0 AS live,0 AS has_draft
        FROM retired_publications WHERE julianday(due) BETWEEN julianday(?) - 1 AND julianday(?) + 2
        UNION ALL
        SELECT json_extract(r.data,'$.content_id'),json_extract(r.data,'$.revision'),
               json_extract(r.data,'$.publish_at'),
               CASE WHEN json_extract(r.data,'$.consent_withdrawn_at') IS NOT NULL THEN 'safety'
                    ELSE json_extract(r.data,'$.state') END,{_action("r.data")},
               json_extract(r.data,'$.version'),1,
               EXISTS(SELECT 1 FROM objects c WHERE c.id=json_extract(r.data,'$.content_id') AND c.kind='content')
        FROM objects r WHERE r.kind='content_release'
          AND json_extract(r.data,'$.state') IN ('scheduled','paused','needs_attention','published')
          AND (json_extract(r.data,'$.consent_withdrawn_at') IS NULL OR
               julianday(json_extract(r.data,'$.consent_withdrawn_at')) >= julianday(json_extract(r.data,'$.publish_at')))
          AND julianday(json_extract(r.data,'$.publish_at')) BETWEEN julianday(?) - 1 AND julianday(?) + 2"""
    slots = {}
    for row in db.execute(query, (day,) * 4):
        if not isinstance(row["content"], str) or type(row["revision"]) is not int:
            continue
        try:
            instant = datetime.fromisoformat(row["due"])
        except (ValueError, TypeError):
            continue
        if instant.tzinfo and instant <= now and instant.astimezone(zone).date().isoformat() == day:
            slots[row["content"], row["revision"], instant] = row
    return slots


def _gate(store, db, policy):
    from ..execution_pause import dispatch_block

    if not policy["enabled"] or policy["paused"] or not policy["modules"]["publish"] or not active(store, db):
        return "blocked"
    if store.workspace:
        gate = account_state(db, scope_account(store, db), cleanup=False)
        if gate["held"]:
            return "takeover"
        if gate["conflict"]:
            return "safety"
    if dispatch_block(store, db):
        return "safety"
    return "waiting" if worker_status(db)["online"] else "offline"


def _unadmitted(row, task, gate, version):
    if not row["live"] or row["reason"] == "safety":
        return row["reason"]
    if row["reason"] != "scheduled" or row["version"] != version:
        return "blocked"
    if task in {"skipped", "cancelled", "superseded"}:
        return "cancelled"
    if task == "manual":
        return "takeover"
    if task == "review":
        return "blocked"
    if not row["has_draft"]:
        return "blocked"
    return gate


def _count(counts, outcome, code=None):
    if code in TAKEOVER_CODES or outcome == "takeover":
        counts["takeover"] += 1
    if code in SAFETY_CODES or outcome == "safety":
        counts["safety"] += 1
    if outcome in ("takeover", "safety", "capacity", "offline"):
        counts["blocked"] += 1
    if outcome not in ("takeover", "safety"):
        counts[outcome] += 1


def report(store, db, policy, day, now, predicate):
    from .quality import action_rows, outcome_of
    slots = _slots(db, day, now, ZoneInfo(policy["timezone"]))
    ids = {slot["action_id"] for slot in slots.values() if slot["action_id"]}
    rows = action_rows(db, predicate, "a.id IN (SELECT value FROM json_each(?))", (json.dumps(list(ids)),))
    outcomes = {row["id"]: row for row in rows}
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    gate = _gate(store, db, policy) if slots else None
    epoch = (store.scope or {}).get("run_epoch")
    tasks = dict(db.execute("SELECT slot,state FROM operator_tasks WHERE day=? AND epoch=? AND stage='publish'",
                            (day, epoch)))
    counts = Counter(total=len(slots))
    oldest = None
    for (content, revision, instant), row in slots.items():
        if row["action_id"]:
            counts["admitted"] += 1
            action = outcomes.get(row["action_id"])
            if action is None:
                counts["missing"] += 1
                continue
            outcome = outcome_of(action)
            if outcome == "unresolved":
                outcome = action["state"]
            _count(counts, outcome, action["code"])
            continue
        counts["not_admitted"] += 1
        task = tasks.get(f"content-release:{content}:{revision}")
        reason = _unadmitted(row, task, gate, version)
        _count(counts, reason)
        if row["has_draft"] and reason != "cancelled" and (oldest is None or instant < oldest[0]):
            oldest = instant, content, reason

    return {**{key: counts[key] for key in FIELDS}, "platform": "xiaohongshu", "kind": "publish",
            "oldest": {"id": oldest[1], "at": oldest[0].isoformat(), "reason": oldest[2]} if oldest else None,
            "admitted_ratio": counts["confirmed"] / counts["admitted"] if counts["admitted"] else None,
            "all_ratio": counts["confirmed"] / len(slots) if slots else None}

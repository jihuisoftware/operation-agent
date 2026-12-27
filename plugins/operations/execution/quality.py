"""Read-only measurements for durable actions, independent of attempts and transient workers."""
from collections import Counter
from datetime import UTC, date, datetime
import json
from statistics import median

from ..policy import local_day
from ..publication_status import CHECK_FAILED_SQL, PLATFORM_PUBLISHED_SQL, complete
from . import publication_due

# Only a real transition starts a clock. Opening an old topic must not fabricate one.
SCHEMA = publication_due.SCHEMA + """
CREATE TABLE IF NOT EXISTS action_waits(
    action_id TEXT PRIMARY KEY, started TEXT NOT NULL, first_check TEXT);
CREATE TRIGGER IF NOT EXISTS action_wait_start AFTER UPDATE OF state ON actions
WHEN NEW.state IN ('unknown','submitted') AND OLD.state NOT IN ('unknown','submitted') BEGIN
    INSERT OR REPLACE INTO action_waits VALUES(NEW.id,strftime('%Y-%m-%dT%H:%M:%fZ','now'),NULL);
END;
CREATE TRIGGER IF NOT EXISTS action_wait_retry AFTER UPDATE OF state ON actions
WHEN NEW.state='queued' AND OLD.state!='queued' BEGIN
    DELETE FROM action_waits WHERE action_id=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS action_wait_remove AFTER DELETE ON actions BEGIN
    DELETE FROM action_waits WHERE action_id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS action_wait_check AFTER UPDATE OF state ON commands
WHEN NEW.kind='verify' AND NEW.state='running' AND OLD.state='queued' BEGIN
    UPDATE action_waits SET first_check=strftime('%Y-%m-%dT%H:%M:%fZ','now')
    WHERE action_id=json_extract(NEW.payload,'$.verification_action_id') AND first_check IS NULL;
END;
CREATE TRIGGER IF NOT EXISTS action_wait_manual AFTER INSERT ON objects
WHEN NEW.kind='manual_conclusion' BEGIN
    UPDATE action_waits SET first_check=NEW.created
    WHERE action_id=json_extract(NEW.data,'$.action_id') AND first_check IS NULL;
END;
CREATE INDEX IF NOT EXISTS action_quality_day ON actions(day,kind);
CREATE INDEX IF NOT EXISTS pending_action_day ON actions(day,kind) WHERE state IN ('submitted','unknown');
"""

FIELDS = ("total", "claimed", "confirmed", "confirmed_claimed", "queued", "executing", "unresolved",
          "unknown", "submitted", "content_pending", "not_found", "failed", "blocked", "cancelled",
          "takeover", "manual", "late", "page", "direct", "checks")
PLATFORMS = {"xiaohongshu", "zhihu", "weibo", "bilibili", "wechat", "douyin"}


def _seconds(started, end):
    if not started or not end:
        return None
    seconds = (end - datetime.fromisoformat(started)).total_seconds()
    return round(seconds, 3) if seconds >= 0 else None


def _timing(row, now):
    start = row["started"]
    check = datetime.fromisoformat(row["first_check"]) if row["first_check"] else None
    return {"started": start, "seconds": _seconds(start, now), "first_check_seconds": _seconds(start, check)}


def annotate(db, items):
    now = datetime.now(UTC)
    clocks = {r["action_id"]: _timing(r, now) for r in db.execute(
        "SELECT * FROM action_waits WHERE action_id IN (SELECT value FROM json_each(?))",
        (json.dumps([item["id"] for item in items]),))}
    for item in items:
        item["timing"] = clocks.get(item["id"])


def _pending(db, now, predicate):
    rows = db.execute(f"""SELECT a.id,w.started,w.first_check FROM actions a
        LEFT JOIN action_waits w ON w.action_id=a.id WHERE {predicate}""")
    total = untimed = 0
    oldest = None
    for row in rows:
        total += 1
        item = _timing(row, now)
        if item["seconds"] is None:
            untimed += 1
        elif oldest is None or item["seconds"] > oldest["seconds"]:
            oldest = {"id": row["id"], **item}
    return {"total": total, "oldest": oldest, "untimed": untimed}


def action_rows(db, predicate, where, parameters):
    # Do not project the payload, message text, proof, account or command identifiers.
    return db.execute(f"""SELECT a.id,a.kind,a.state,w.started,w.first_check,
        coalesce(json_extract(a.data,'$.platform'),'xiaohongshu') AS platform,
        EXISTS(SELECT 1 FROM commands c WHERE c.action_id=a.id AND c.worker IS NOT NULL
               AND c.kind IN ('publish','interact')) AS claimed,
        {predicate} AS unresolved, {PLATFORM_PUBLISHED_SQL} AS visible, {CHECK_FAILED_SQL} AS not_found,
        json_extract(a.result,'$.publication') AS publication,
        json_extract(a.result,'$.verification_stale') AS stale,
        coalesce(json_extract(a.result,'$.evidence'),'')!='' AS evidence,
        json_extract(a.result,'$.manual_verification.state')=a.state
            AND coalesce(json_extract(a.result,'$.manual_verification.evidence'),'')!='' AS manual,
        json_extract(a.result,'$.late_receipt') AS late,
        json_extract(a.result,'$.verified_by') AS verified_by,
        json_extract(a.result,'$.error_code') AS code
        FROM actions a LEFT JOIN action_waits w ON w.action_id=a.id WHERE {where}""", parameters)


def outcome_of(row):
    state = row["state"]
    if row["unresolved"]:
        return "unresolved"
    if row["kind"] == "publish" and row["not_found"]:
        return "not_found"
    if state in ("published", "confirmed"):
        result = {"evidence": bool(row["evidence"]), "verification_stale": bool(row["stale"])}
        if row["publication"]:
            result["publication"] = json.loads(row["publication"])
        if row["manual"] or complete({"state": state, "result": result}):
            return "confirmed"
    if row["kind"] == "publish" and row["visible"]:
        return "content_pending"
    return "failed" if state == "confirmed_not_published" else state


def _source(row):
    if row["manual"]:
        return "manual"
    if row["verified_by"] == "page":
        return "page"
    return "late" if row["late"] else "direct"


def _observe(counts, delays, row):
    outcome = outcome_of(row)
    counts["total"] += 1
    counts["claimed"] += row["claimed"]
    counts[outcome] += 1
    if outcome == "unresolved":
        counts[row["state"]] += 1
    if outcome == "confirmed":
        counts["confirmed_claimed"] += row["claimed"]
        counts[_source(row)] += 1
    if row["code"] in ("PHONE_TAKEOVER", "CONTROL_PAUSED"):
        counts["takeover"] += 1
    if row["first_check"]:
        delay = _seconds(row["started"], datetime.fromisoformat(row["first_check"]))
        if delay is not None:
            delays.append(delay)


def _summary(key, counts, delays):
    claimed = counts["claimed"]
    return {"platform": key[0], "kind": key[1], **{name: counts[name] for name in FIELDS},
            "checks": len(delays), "first_check_median_seconds": median(delays) if delays else None,
            "unresolved_ratio": counts["unresolved"] / counts["total"],
            "success_ratio": counts["confirmed_claimed"] / claimed if claimed else None}


def report(store, day=""):
    from ..attention import SOURCES
    from . import notification_quality, phone_quality

    if day and date.fromisoformat(day).isoformat() != day:
        raise ValueError("请选择有效的运营日期")
    groups = {}
    predicate = SOURCES["unverified"][1]
    with store.connection() as db:
        db.execute("BEGIN")
        policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
        now = datetime.now(UTC)
        day = day or local_day(policy, now)
        pending = _pending(db, now, predicate)
        notifications = notification_quality.report(store, db, day, now)
        phones = phone_quality.report(store, db, day, policy, now)
        scheduled = publication_due.report(store, db, policy, day, now, predicate)
        for row in action_rows(db, predicate, "a.day=?", (day,)):
            platform = row["platform"] if row["platform"] in PLATFORMS else "other"
            counts, delays = groups.setdefault((platform, row["kind"]), (Counter(), []))
            _observe(counts, delays, row)
    scope = store.scope or {}
    return {"day": day, "as_of": now.isoformat(), "pending": pending, "notifications": notifications,
            "scheduled_publications": scheduled, "phone_replies": phones,
            "business_id": scope.get("business_id"), "topic_id": scope.get("id"),
            "groups": [_summary(key, *groups[key]) for key in sorted(groups)]}

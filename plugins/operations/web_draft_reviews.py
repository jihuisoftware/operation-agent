"""Reversible operator observations. They never alter readback evidence or duplicate guards."""
from datetime import UTC, datetime
import time
from uuid import uuid4

from . import web_draft_transfer, web_lessons

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_draft_reviews(
    effect TEXT PRIMARY KEY REFERENCES web_draft_transfers(effect) ON DELETE CASCADE,
    decision TEXT, reviewed TEXT, revision TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS pending_draft_transfers ON web_draft_transfers(topic,started)
    WHERE outcome='uncertain';
CREATE TRIGGER IF NOT EXISTS purge_draft_reviews AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM web_draft_reviews WHERE effect IN (SELECT effect FROM web_draft_transfers WHERE topic=NEW.id);
END;
"""
DECISIONS = ("draft", "public", "handled")
STALE = "填写记录、账号或核对已变化，请重新查看填写记录。"
FIELDS = (web_lessons.FIELDS - {"action", "rule"}) | {"issued", "page", "uncertain_only", "pending_only"}


def validate(body):
    if (type(body.get("issued")) is not int or not 0 <= int(time.time()) - body["issued"] < 90
            or type(body.get("pending_only")) is not bool or (body["pending_only"] and body.get("uncertain_only"))):
        raise ValueError(STALE)
    if body["action"] == "review_fill":
        if (type(body.get("position")) is not int or body.get("choice") not in (*DECISIONS, "reopen")
                or not web_lessons.fingerprint(body.get("review"))):
            raise ValueError(STALE)
        return FIELDS | {"action", "position", "choice", "review"}
    return FIELDS | {"action"}


def choices(body, stamp, row, position):
    from .web_automation import digest

    if row["outcome"] != "uncertain" or time.time() < row["started"] + web_draft_transfer.TRANSFER_SECONDS:
        return {}
    binding = [stamp, {field: body[field] for field in FIELDS}, position, dict(row)]
    allowed = ("reopen",) if row["decision"] else DECISIONS
    return {choice: digest(["draft-review", binding, choice]) for choice in allowed}


def change(db, body, stamp, rows):
    index = body["position"]
    if not 0 <= index < len(rows):
        raise ValueError(STALE)
    row, decision = rows[index], body["choice"]
    if (not 0 <= int(time.time()) - body["issued"] < 90
            or choices(body, stamp, row, index).get(decision) != body["review"]):
        raise ValueError(STALE)
    # A reopened entry keeps a fresh revision so a previously confirmed
    # choice cannot apply again, even with the same page and clock second.
    reviewed = datetime.now(UTC).isoformat() if decision != "reopen" else None
    db.execute("INSERT OR REPLACE INTO directory.web_draft_reviews(effect,decision,reviewed,revision) VALUES (?,?,?,?)",
               (row["effect"], decision if reviewed else None, reviewed, uuid4().hex))

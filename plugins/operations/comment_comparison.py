"""Compare an incomplete phone reference by hand. Never upgrade it to platform evidence."""
import hashlib
import json
import uuid

from . import phone_review

SCHEMA = """
CREATE INDEX IF NOT EXISTS web_comment_post ON web_comment_evidence(post);
CREATE TABLE IF NOT EXISTS phone_comment_checks(
 ref TEXT PRIMARY KEY REFERENCES phone_comment_refs(id) ON DELETE CASCADE,
 generation TEXT NOT NULL, message TEXT NOT NULL, evidence TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS comment_check_removed AFTER DELETE ON phone_comment_refs BEGIN
 DELETE FROM phone_comment_checks WHERE ref=OLD.id;
END;
"""
ACTIONS = ("compare_options", "remember_comparison", "clear_comparison")
_SELECT = """SELECT e.rowid AS cursor,e.message,e.native,e.received,m.item,m.revision
             FROM directory.web_comment_evidence e JOIN directory.inbound_messages m ON m.id=e.message
             WHERE e.post=? AND m.topic=? AND m.slot=? AND m.account=? AND m.kind='reply'
               AND m.target=e.native"""
_INVALID = "线索、网页评论或核对记录已变化，请刷新手机线索"


def _digest(*values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _target(lead):
    return lead["post"], lead["topic"], lead["slot"], lead["principal"]


def _message(db, lead, message):
    return db.execute(_SELECT + " AND e.message=?", (*_target(lead), message)).fetchone()


def _evidence(row):
    # Changes to the approval flow or observation time do not change the comment.
    item = json.loads(row["item"])
    return _digest(row["message"], row["received"], item.get("sender_id"), item.get("text"))


def _review(scope, lead):
    return _digest(scope, lead["id"], _target(lead), lead["generation"])


def describe(db, scope, lead):
    result = {"review": _review(scope, lead)}
    if lead["checked_message"]:
        row = _message(db, lead, lead["checked_message"])
        if row and lead["evidence"] == _evidence(row):
            result["comment"] = row["native"]
        else:
            result["changed"] = True
    return result


def _candidate(review, row):
    text = json.loads(row["item"]).get("text")
    return {"message": row["message"], "comment": row["native"], "received": row["received"],
            "text": text if isinstance(text, str) else "",
            "review": _digest(review, row["revision"], _evidence(row))}


def _options(db, body, lead, review):
    phone_review.require(body, review)
    before = body.get("before", 0)
    if type(before) is not int or not 0 <= before < 2**63:
        raise ValueError("网页评论页码无效")
    rows = db.execute(_SELECT + " AND e.rowid<? ORDER BY e.rowid DESC LIMIT 11",
                      (*_target(lead), before or 2**63 - 1)).fetchall()
    return {"items": [_candidate(review, row) for row in rows[:10]],
            "next": rows[9]["cursor"] if len(rows) > 10 else None}


def _record(db, lead, message="", evidence=""):
    # Keep a new generation on undo so a late response cannot recreate a cleared note.
    db.execute("""INSERT INTO directory.phone_comment_checks VALUES(?,?,?,?)
               ON CONFLICT(ref) DO UPDATE SET generation=excluded.generation,
               message=excluded.message,evidence=excluded.evidence""",
               (lead["id"], uuid.uuid4().hex, message, evidence))


def handle(db, body, keys, scope):
    action = body["action"]
    extra = {"compare_options": {"before"}, "remember_comparison": {"message"}, "clear_comparison": set()}
    if set(body) - extra[action] != {"action", "id", "review"} or not isinstance(body["id"], str):
        raise ValueError(_INVALID)
    lead = db.execute("""SELECT r.*,c.generation,c.message AS checked_message
                      FROM directory.phone_comment_refs r LEFT JOIN directory.phone_comment_checks c ON c.ref=r.id
                      WHERE r.topic=? AND r.slot=? AND r.principal=? AND r.id=? AND r.native=''""",
                      (*keys, body["id"])).fetchone()
    if not lead:
        raise ValueError(_INVALID)
    review = _review(scope, lead)
    if action == "clear_comparison":
        phone_review.require(body, review)
        if not lead["checked_message"]:
            raise ValueError(_INVALID)
        _record(db, lead)
        return {"state": "cleared"}
    if lead["checked_message"]:
        raise ValueError(_INVALID)
    if action == "compare_options":
        return _options(db, body, lead, review)
    message = body.get("message")
    row = _message(db, lead, message) if isinstance(message, str) else None
    if not row:
        raise ValueError(_INVALID)
    selected = _candidate(review, row)
    phone_review.require(body, selected["review"])
    if not selected["text"].strip():
        raise ValueError("网页通知缺少原文，请在平台核对")
    _record(db, lead, message, _evidence(row))
    return {"state": "compared"}

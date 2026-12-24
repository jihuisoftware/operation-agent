"""Quarantine contradictory, authenticated references for a single public comment."""
import json

SCHEMA = """
CREATE TABLE IF NOT EXISTS comment_conflicts(
 command_id TEXT PRIMARY KEY, original TEXT NOT NULL, other TEXT NOT NULL, received TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS comment_conflicts_delete AFTER DELETE ON commands BEGIN
 DELETE FROM comment_conflicts WHERE command_id=OLD.id; END;
"""


def quarantine(store, db, check, proof):
    """Both references have already passed the same permit, author, post and baseline checks."""
    if check["disputed"]:
        return True
    original = json.loads(check["proof"] or check["result"])
    if (original.get("state") != "confirmed" or not original.get("comment_id")
            or not proof.get("comment_id") or original["comment_id"] == proof["comment_id"]):
        return False
    from ..policy import now_iso
    from ..review_queue import load, save
    from ..store import encoded
    from ..workspace_execution import release_account, sync_actions
    from .writes import record_receipt

    command, action = check["command_id"], check["action_id"]
    ids = [original["comment_id"], proof["comment_id"]]
    at = now_iso()
    db.execute("INSERT INTO comment_conflicts VALUES (?,?,?,?)", (command, *ids, at))
    conflict = {"state": "unknown", "submitted": True, "dispatch_state": "submission_started",
                "error_code": "COMMENT_EVIDENCE_CONFLICT", "evidence_conflict": ids,
                "note_id": check["note"], "url": proof["url"], "observed_at": at,
                "error": "同一次发送收到不同评论编号，请人工核对原帖"}
    record_receipt(db, check["attempt"], conflict)
    if not _current(db, command, action):
        return True

    result = encoded(conflict)
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (result, command))
    db.execute("UPDATE actions SET state='unknown',result=? WHERE id=?", (result, action))
    tracking = load(db, action)
    db.execute("UPDATE commands SET state='cancelled' WHERE id=? AND kind='verify' AND state='queued'",
               (tracking.get("command_id"),))
    save(db, action, {**tracking, "action_id": action, "command_id": None, "state": "needs_attention",
                      "reason": "evidence_conflict", "next_check_at": None, "evidence_conflict": ids})
    release_account(store, db, command, check["worker"])
    db.execute("DELETE FROM operator.submissions WHERE command=?", (command,))
    sync_actions(store, db)
    return True


def _current(db, command, action):
    row = db.execute("SELECT state,result FROM actions WHERE id=? AND kind='comment'", (action,)).fetchone()
    if not row or row["state"] not in {"confirmed", "executing", "unknown", "submitted"}:
        return False
    if json.loads(row["result"]).get("manual_verification"):
        return False
    latest = db.execute("SELECT id FROM commands WHERE action_id=? ORDER BY rowid DESC LIMIT 1", (action,)).fetchone()
    return latest and latest[0] == command

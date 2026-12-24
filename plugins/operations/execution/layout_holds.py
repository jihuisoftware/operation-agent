"""Distinguish note-specific comment failures from layout holds. Never issue a command here."""

import json

from ..business_run import active
from ..phone_review import stamp
from ..policy import now_iso


DRIFT = {"comment": "COMMENT_LAYOUT_CHANGED", "publish": "PUBLISH_LAYOUT_CHANGED"}
LABELS = {"comment": "主动评论", "publish": "图文发布"}
SETTLED = ("blocked", "confirmed", "published", "confirmed_not_published", "failed")


def comment_only(result):
    """The write ledger normalizes any consumed permit to an uncertain submission."""
    from ..publication_attempts import unsent_receipt

    if result.get("error_code") != DRIFT["comment"]:
        return False
    if result.get("state") == "blocked":
        return unsent_receipt(result)
    return (result.get("state") in ("unknown", "submitted") and result.get("submitted") is True
            and result.get("dispatch_state") == "submission_started")


def scope_legacy_comments(db):
    """Retain the old evidence without marking a page as reviewed or replaying a write."""
    rows = db.execute("""
        SELECT b.id,b.data,c.result FROM objects b
        JOIN commands c ON c.id=json_extract(b.data,'$.command_id')
        JOIN actions a ON a.id=c.action_id AND a.id=json_extract(b.data,'$.action_id')
        WHERE b.kind='block' AND json_extract(b.data,'$.kind')='comment'
          AND json_extract(b.data,'$.error_code')=? AND json_extract(b.data,'$.transfer_id') IS NULL
          AND c.kind='interact' AND c.state='done' AND a.kind='comment'
          AND json_extract(c.payload,'$.kind')='comment'
          AND json_extract(c.payload,'$.target')=json_extract(a.data,'$.target')
          AND json_extract(a.data,'$.target') LIKE 'note:_%'
          AND json_extract(c.payload,'$.account_id')=json_extract(a.data,'$.account_id')
          AND a.state=json_extract(c.result,'$.state')
    """, (DRIFT["comment"],)).fetchall()
    for key, data, result in rows:
        if comment_only(json.loads(result)):
            db.execute("UPDATE objects SET kind='comment_layout_history' WHERE id=? AND kind='block' AND data=?",
                       (key, data))


def _command_guard(name, event):
    # Older writers do not call require_available. Keep the final check in the
    # topic database so a rollback cannot turn a policy edit into permission.
    return f"""
    CREATE TRIGGER IF NOT EXISTS {name} BEFORE {event} ON commands
    WHEN NEW.state IN ('queued','running') AND NEW.kind IN ('publish','interact')
      AND EXISTS (
        SELECT 1 FROM objects WHERE kind='block' AND (
          (NEW.kind='publish' AND json_extract(data,'$.kind')='publish'
             AND json_extract(data,'$.error_code')='{DRIFT["publish"]}')
          OR (NEW.kind='interact' AND json_extract(NEW.payload,'$.kind')='comment'
             AND json_extract(data,'$.kind')='comment'
             AND json_extract(data,'$.error_code')='{DRIFT["comment"]}')))
    BEGIN
      SELECT RAISE(ABORT,'页面已变化，该操作已暂停，请回到新版核对原动作');
    END;
    """


SCHEMA = (
    _command_guard("layout_hold_queue", "INSERT")
    + _command_guard("layout_hold_claim", "UPDATE OF state")
    + f"""
    CREATE TRIGGER IF NOT EXISTS layout_hold_review BEFORE UPDATE OF kind ON objects
    WHEN OLD.kind='block' AND NEW.kind='block_recovered'
      AND json_extract(OLD.data,'$.error_code') IN ('{DRIFT["publish"]}','{DRIFT["comment"]}')
      AND json_type(NEW.data,'$.layout_reviewed') IS NOT 'true'
    BEGIN
      SELECT RAISE(ABORT,'页面已变化，该操作已暂停，不能自动恢复');
    END;
    """
)


def summary(db, kind):
    """Find the original action independently of filters, paging and receipt settlement."""
    row = db.execute(
        """SELECT a.id,a.day,a.state,json_extract(b.data,'$.transfer_id') FROM objects b
           LEFT JOIN actions a ON a.id=json_extract(b.data,'$.action_id') AND a.kind=?
           WHERE b.kind='block' AND json_extract(b.data,'$.kind')=?
             AND json_extract(b.data,'$.error_code')=?
           ORDER BY a.id IS NULL, b.rowid LIMIT 1""",
        (kind, kind, DRIFT[kind]),
    ).fetchone()
    if not row:
        return None
    if row[3]:
        return {"action_id": None, "day": None, "pending": True, "transferred": True}
    return {"action_id": row[0], "day": row[1], "pending": row[2] not in SETTLED}


def message(kind):
    return LABELS[kind] + "入口已变化，该能力已暂停。请在原动作中核对页面和结果后恢复。"


def warning(db, kind):
    if kind in DRIFT and db.execute(
        """SELECT 1 FROM objects WHERE kind='block'
           AND json_extract(data,'$.kind')=? AND json_extract(data,'$.error_code')=? LIMIT 1""",
        (kind, DRIFT[kind]),
    ).fetchone():
        return message(kind)
    return None


def require_available(db, kind):
    if reason := warning(db, kind):
        raise ValueError(reason)


def _block(db, identity, kind):
    return db.execute("""SELECT id,data FROM objects WHERE kind='block'
        AND json_extract(data,'$.kind')=? AND json_extract(data,'$.error_code')=?
        AND json_extract(data,'$.action_id')=?""", (kind, DRIFT[kind], identity)).fetchone()


def _status(store, db, action, hold):
    pending = action["state"] not in SETTLED
    review = None
    if not pending and store.workspace and active(store, db):
        version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
        review = stamp(store, db, action["kind"] + "-layout", hold["id"], version,
                       action["id"], action["state"], action["result"])
    return {"pending": pending, "review": review}


def review(store, db, action):
    hold = _block(db, action["id"], action["kind"]) if action["kind"] in DRIFT else None
    return _status(store, db, action, hold) if hold else None


def resume(store, identity, kind, body):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        action = db.execute("SELECT * FROM actions WHERE kind=? AND id=?", (kind, identity)).fetchone()
        hold = _block(db, identity, kind)
        if not action or not hold:
            raise ValueError("该动作没有待恢复的页面检查，请刷新")
        current = _status(store, db, action, hold)
        if not current["review"] or body != {"review": current["review"]}:
            raise ValueError("请先核对原结果，刷新后重新确认当前主题、账号和页面")
        block = json.loads(hold["data"])
        block.update(layout_reviewed=True, recovered_at=now_iso(),
                     recovery_reason=f"操作员已核对{LABELS[kind]}控件，仅恢复后续任务")
        db.execute("UPDATE objects SET kind='block_recovered',data=? WHERE id=?",
                   (json.dumps(block, ensure_ascii=False), hold["id"]))
        store.write_event(db, "capability_recovered", {
            "kind": kind, "action_id": identity, "block_id": hold["id"], "reason": block["recovery_reason"],
        })
    return True

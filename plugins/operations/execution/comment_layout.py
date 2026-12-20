"""Only the reviewed action can lift its own comment hold. Never issue a command here."""

import json

from ..browser_failures import COMMENT_DRIFT
from ..business_run import active
from ..phone_review import stamp
from ..policy import now_iso


def _block(db, identity):
    return db.execute("""SELECT id,data FROM objects WHERE kind='block'
        AND json_extract(data,'$.kind')='comment' AND json_extract(data,'$.error_code')=?
        AND json_extract(data,'$.action_id')=?""", (COMMENT_DRIFT, identity)).fetchone()


def _status(store, db, action, hold):
    pending = action["state"] not in ("blocked", "confirmed", "confirmed_not_published", "failed")
    review = None
    if not pending and store.workspace and active(store, db):
        version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
        review = stamp(store, db, "comment-layout", hold["id"], version, action["id"], action["state"], action["result"])
    return {"pending": pending, "review": review}


def review(store, db, action):
    hold = _block(db, action["id"])
    return _status(store, db, action, hold) if hold else None


def resume(store, identity, body):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        action = db.execute("SELECT * FROM actions WHERE kind='comment' AND id=?", (identity,)).fetchone()
        hold = _block(db, identity)
        if not action or not hold:
            raise ValueError("该评论没有待恢复的页面检查，请刷新")
        current = _status(store, db, action, hold)
        if not current["review"] or body != {"review": current["review"]}:
            raise ValueError("请先核对原结果，刷新后重新确认当前主题、账号和页面")
        block = json.loads(hold["data"])
        block.update(recovered_at=now_iso(), recovery_reason="操作员已核对主动评论控件，仅恢复后续任务")
        db.execute("UPDATE objects SET kind='block_recovered',data=? WHERE id=?",
                   (json.dumps(block, ensure_ascii=False), hold["id"]))
        store.write_event(db, "capability_recovered", {
            "kind": "comment", "action_id": identity, "block_id": hold["id"], "reason": block["recovery_reason"],
        })
    return True

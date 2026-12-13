"""Optional operator notes pinned to a verified account, topic and discussion."""

import json
import hashlib

from .business_run import active
from .operator_targets import account_identity
from .store import encoded
from .policy import now_iso


def key(row):
    thread = json.loads(row["item"]).get("thread_id")
    if not isinstance(thread, str) or not thread.strip():
        return None
    return (
        "thread-note:"
        + hashlib.sha256(
            encoded(
                [row["topic"], row["slot"], row["account"], row["kind"], thread]
            ).encode()
        ).hexdigest()
    )


def read(db, row):
    record = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='thread_note'", (key(row),)
    ).fetchone()
    return (
        json.loads(record[0])
        if record
        else {"revision": 0, "text": "", "enabled": True}
    )


def edit(store, identity, body=None):
    from .message_review import owned
    from .message_storage import initialize

    initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if body is not None else "BEGIN")
        row = owned(store, db, identity)
        platform = "zhihu" if row["kind"].startswith("zhihu:") else "xiaohongshu"
        if (
            not active(store, db)
            or not key(row)
            or not row["account"]
            or row["account"] != account_identity(db, row["slot"], platform)
        ):
            raise ValueError("该讨论缺少稳定标识或登录账号已变化")
        note = read(db, row)
        if body is None:
            return {k: note[k] for k in ("text", "revision", "enabled")}
        text = body.get("text")
        enabled = body.get("enabled")
        if (
            body.get("revision") != note["revision"]
            or body.get("epoch") != store.scope["run_epoch"]
        ):
            raise ValueError("对话记录已变化，请重新读取")
        if not isinstance(text, str) or len(text) > 300 or type(enabled) is not bool:
            raise ValueError("跟进记录最多 300 字")
        saved = {
            "text": text.strip(),
            "enabled": enabled,
            "revision": note["revision"] + 1,
        }
        db.execute(
            "INSERT OR REPLACE INTO objects VALUES (?,'thread_note',?,?)",
            (key(row), encoded(saved), now_iso()),
        )
        return saved

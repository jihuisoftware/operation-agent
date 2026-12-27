"""Short-lived foreground decisions, bound to a caller-specific slot and a verified sample."""

import re
from uuid import uuid4

from .web_automation import digest


def issue(db, slot, stamp, field, now, expiry):
    nonce = uuid4().hex
    db.execute("DELETE FROM directory.web_draft_previews WHERE expires<=?", (now,))
    db.execute(
        "INSERT OR REPLACE INTO directory.web_draft_previews VALUES (?,?,?)",
        (slot, digest([stamp, field, nonce]), expiry),
    )
    return {field: nonce, "expires": expiry}


def consume(db, slot, stamp, field, body, now, stale):
    token = body[field]
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError(stale)
    row = db.execute(
        """DELETE FROM directory.web_draft_previews
                         WHERE owner=? AND approval=? AND expires>? RETURNING expires""",
        (slot, digest([stamp, field, token]), now),
    ).fetchone()
    if not row:
        raise ValueError(stale)
    return row[0]

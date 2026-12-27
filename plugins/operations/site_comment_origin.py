"""Check exactly one original comment from a held, previously verified notification list."""

import hashlib
import json
import time

from . import web_lessons, web_notification_sections
from .web_automation import digest

FIELDS = {
    "comment_begin": {"message", "match", "purpose"},
    "comment_finish": {"message", "match", "purpose", "ticket", "proof"},
}
STALE = "原评论、办理进度或已复核回复已变化，请回到消息处理重新选择"


def compact(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def remember(rule, rows, items):
    # A list item ID has meaning only under its original channel and schema.
    # Never infer a historical binding from similar text or a later import.
    if "channel" not in rule:
        return
    layout = digest(rule)
    for (ident, _), item in zip(rows, items, strict=True):
        item["site_origin"] = {"channel": rule["channel"], "rule": layout, "row": compact(ident)}


def reference(current, row):
    origin = json.loads(row["item"]).get("site_origin")
    if (
        not isinstance(origin, dict)
        or origin.get("channel") not in web_notification_sections.CHANNELS
        or not web_lessons.fingerprint(origin.get("rule"))
        or not web_lessons.fingerprint(origin.get("row"))
        or current.state == "pending"
    ):
        return None
    return {
        "match": digest(["origin", current.token, origin]),
        "channel": origin["channel"],
        "reviewed": current.state == "reviewed",
    }


def _source(store, db, body):
    from . import messages, site_reply

    if (
        not web_lessons.fingerprint(body["message"])
        or not web_lessons.fingerprint(body["match"])
        or body["purpose"] not in ("locate", "copy")
    ):
        raise ValueError(STALE)
    row = messages.lookup(store, db, body["message"])
    current = site_reply.review_for(store, db, row)
    ref = reference(current, row)
    if (
        not ref
        or ref["match"] != body["match"]
        or current.book[2:] != (body["site"], body["principal"])
        or (body["purpose"] == "copy" and not ref["reviewed"])
    ):
        raise ValueError(STALE)
    origin = json.loads(row["item"])["site_origin"]
    if origin["rule"] != digest(body["rule"]):
        raise ValueError("请回到原评论所属的列表和栏目，核对已验证的版式")
    return current, origin["row"]


def handle(store, db, body):
    from . import web_page_permits

    current, ident = _source(store, db, body)
    slot = digest(["comment-locate", current.book])
    stamp = digest(["comment-check", body["review"], body["match"], body["purpose"]])
    now = time.time()
    if body["action"] == "comment_begin":
        expires = min(now + 5, body["issued"] + 90)
        if expires <= now:
            raise ValueError(STALE)
        result = web_page_permits.issue(db, slot, stamp, "ticket", now, expires)
        challenge = digest(["comment-selector", result["ticket"]])
        return {**result, "challenge": challenge, "selector": compact([challenge, ident])}

    web_page_permits.consume(db, slot, stamp, "ticket", body, now, STALE)
    challenge = digest(["comment-selector", body["ticket"]])
    if body["proof"] != compact([challenge, ident, current.text]):
        # A mismatch also spends this decision. No approval, message or action changes.
        return {"matched": False}
    if body["purpose"] == "copy":
        return {"matched": True, "text": current.draft["text"]}
    return {"matched": True}

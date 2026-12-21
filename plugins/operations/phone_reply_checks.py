"""Observe the original web notification without releasing the phone or authorizing a send."""
from time import time

from . import phone_review
from .operator_memory import identity

STALE = "接手状态、回复内容或网页账号已变化，请刷新原通知"


def _latest(db, message, stamp):
    return db.execute("""SELECT id,state,expires FROM commands WHERE kind='message_review'
                       AND json_extract(payload,'$.message_id')=? AND json_extract(payload,'$.phone_check')=?
                       ORDER BY rowid DESC LIMIT 1""", (message, stamp)).fetchone()


def _target(store, db, row):
    from .phone_reply_drafts import displayed_reply
    from .shared_inbox import _live_owner

    if not row or row["kind"] != "reply" or row["status"] != "phone_assigned" or row["action_id"]:
        return None
    try:
        topic, slot, principal, version = _live_owner(store, db)
    except ValueError:
        return None
    if (row["topic"], row["slot"], row["account"]) != (topic, slot, principal):
        return None
    material = displayed_reply(store, db, row, version)
    if not material:
        return None
    card, text, _ = material
    return identity("phone-check", card["revision"], row["revision"]), text


def offer(store, db, row):
    target = _target(store, db, row)
    if not target:
        return None
    stamp, _ = target
    last = _latest(db, row["id"], stamp)
    if last and last["state"] in ("queued", "running") and last["expires"] > time():
        return {"state": "checking"}
    return {"state": "unknown" if last else "ready", "review": identity(stamp, last["id"] if last else "")}


def request(store, db, row, body, check):
    from .message_review import command_for

    if not check or not check.get("review"):
        raise ValueError(STALE)
    phone_review.require(body, check["review"])
    target = _target(store, db, row)
    if not target:
        raise ValueError(STALE)
    stamp, text = target
    plan = {"actions": ["reply"], "reply": text, "reason": "只读核对手机回复"}
    command_for(store, db, row, plan, True, phone_check=stamp)
    return {"state": "checking", "message": row["id"]}


def current(store, db, command, payload):
    from . import messages

    if payload.get("verify_only") is not True or payload.get("source") != "reply":
        return False
    try:
        row = messages.lookup(store, db, payload["message_id"])
    except KeyError:
        return False
    target = _target(store, db, row)
    if not target or target[0] != payload["phone_check"]:
        return False
    latest = _latest(db, row["id"], target[0])
    return bool(latest and latest["id"] == command and latest["expires"] > time()
                and payload["proposal"]["actions"] == ["reply"] and payload["proposal"]["reply"] == target[1]
                and payload["account_id"] == row["account"] and payload["target"] == row["target"])


def accept(store, db, command, payload, result):
    from . import message_review, messages

    # Older executors can return a generic "verified" based only on styling.
    if (result.get("state") != "confirmed" or result.get("submitted") is not False
            or result.get("phone_match") != command["id"] or not current(store, db, command["id"], payload)):
        return
    row = messages.lookup(store, db, payload["message_id"])
    reason = "网页在原评论下核对到本账号的相同回复，已办结"
    message_review.update(store, db, row, "handled",
                          {"event": "phone_reply_verified", "command": command["id"]}, reason)
    db.execute("UPDATE directory.inbound_messages SET reply=? WHERE id=?", (payload["proposal"]["reply"], row["id"]))

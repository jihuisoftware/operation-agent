"""Observe the original web notification without releasing the phone or authorizing a send."""
import json
from time import time

from . import phone_review
from .operator_memory import identity

STALE = "接手状态、回复内容或网页账号已变化，请刷新原通知"


def _latest(db, message, stamp):
    return db.execute("""SELECT id,state,expires,json_extract(payload,'$.edited') AS edited,
                              json_extract(result,'$.error_code') AS error_code
                       FROM commands WHERE kind='message_review'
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
    event = json.loads(row["history"])[-1]
    if event["event"] == "phone_edited":
        from .phone_edited import target
        return target(store, db, row, event, version)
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
    if not target[1] and not (last and last["edited"]):
        return None
    disconnected = last and last["error_code"] == "READ_SESSION_ENDED"
    return {"state": "unknown" if last else "ready", "review": identity(stamp, last["id"] if last else ""),
            **({"disconnected": True} if disconnected else {}),
            **({"edited": True} if not target[1] else {})}


def reason(offer, original):
    # An old assignment can still say "checking" even after the last check
    # stopped or the account binding changed. Derive the live status here.
    assigned = offer.get("assigned", {})
    check = assigned.get("web_check", {})
    if check.get("disconnected"):
        return "核对窗口已断开，仍由原手机接手，未确认回复结果"
    if not assigned.get("edited"):
        return original
    if not check:
        return "原回复摘要已失效，请在接手手机重新核对并分享"
    if check["state"] == "checking":
        return "正在核对手机提供的实际回复，网页不会发送"
    return "尚未核实手机填写的实际回复，保留接手状态"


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
    edited = json.loads(_latest(db, row["id"], stamp)["edited"]) if not text else None
    command_for(store, db, row, plan, True, phone_check=stamp, edited=edited)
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
    if not target or target[0] != payload["phone_check"] or bool(payload.get("edited")) == bool(target[1]):
        return False
    latest = _latest(db, row["id"], target[0])
    return bool(latest and latest["id"] == command and latest["expires"] > time()
                and payload["proposal"]["actions"] == ["reply"] and payload["proposal"]["reply"] == target[1]
                and payload["account_id"] == row["account"] and payload["target"] == row["target"])


def accept(store, db, command, payload, result):
    from . import message_review, messages

    # Older executors can return a generic "verified" based only on styling.
    expected = "edited_match" if payload.get("edited") else "phone_match"
    if (result.get("state") != "confirmed" or result.get("submitted") is not False
            or result.get(expected) != command["id"] or not current(store, db, command["id"], payload)):
        return
    row = messages.lookup(store, db, payload["message_id"])
    reason = "网页在原评论下核对到本账号的相同回复，已办结"
    if payload.get("edited"):
        reason = "网页核对到与手机输入一致的本账号回复，已办结，未保存实际回复文字"
    message_review.update(store, db, row, "handled",
                          {"event": "phone_reply_verified", "command": command["id"]}, reason)
    db.execute("UPDATE directory.inbound_messages SET reply=? WHERE id=?", (payload["proposal"]["reply"], row["id"]))

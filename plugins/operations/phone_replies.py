"""One human reply assignment for an exact phone and web comment match."""
import json

from . import phone_reply_checks, phone_review
from .execution import principals

ACTIONS = ("record_reply", "assign_reply", "return_reply", "verify_reply")
STALE = "原通知或手机来源已变化，请刷新后核对平台结果"


def target(row):
    return {"kind": "reply", "account_id": row["account"], "target": row["target"]}


def _protect(db, row, status):
    # Keep the account-wide target across logout and slot changes, without charging a web action.
    record = "phone-reply:" + row["id"]
    if status == "phone_returned":
        db.execute("DELETE FROM directory.principal_targets WHERE topic=? AND slot=? AND record=?",
                   (row["topic"], row["slot"], record))
    else:
        principals.record(db, row["slot"], row["topic"], target(row), None, record)


def _choice(review, item, action):
    from .shared_inbox import _digest

    phone, sequence = item["phone"], item["sequence"]
    return {"phone": phone, "sequence": sequence, "review": _digest(review, action, phone, sequence)}


def offer(store, db, row, observations):
    from . import web_control
    from .phone_reply_drafts import assignment_view
    from .shared_inbox import _live_owner

    # Keep an assignment resolvable after all the phone references have been withdrawn.
    assigned = row["status"] == "phone_assigned"
    mobile = [item for item in observations if item["surface"] == "android"]
    if (row["kind"] != "reply" or row["action_id"] or row["phone_recheck"]
            or row["status"] not in ("auto", "manual", "working", "review_generate", "review_pending",
                                     "review_approved", "needs_answer", "phone_assigned", "phone_returned")
            or not (assigned or mobile)):
        return None
    try:
        topic, slot, principal, version = _live_owner(store, db)
        if not assigned:
            principals.check(db, slot, target(row))
    except ValueError:
        return None
    if (row["topic"], row["slot"], row["account"]) != (topic, slot, principal):
        return None
    evidence = db.execute("SELECT post,native FROM directory.web_comment_evidence WHERE message=?",
                          (row["id"],)).fetchone()
    if not evidence or evidence["native"] != row["target"] or not json.loads(row["item"]).get("text"):
        return None
    event = json.loads(row["history"])[-1] if assigned else None
    view = assignment_view(store, db, row, event, version) if assigned else {}
    if view.get("displayed"):
        check = phone_reply_checks.offer(store, db, row)
        if check:
            view["web_check"] = check
    review = phone_review.stamp(store, db, "phone-reply", principal, version, web_control.revision(store, db),
                                row["id"], row["revision"], row["status"], row["item"], *evidence, observations, view)
    result = {"post": evidence["post"], "comment": evidence["native"], "review": review}
    if assigned:
        result["assigned"] = {**_choice(review, event, "return_reply"), **view}
    elif row["status"] != "working":
        result["choices"] = [_choice(review, item, "assign_reply") for item in mobile]
    return result


def _decision(body, current):
    action = body["action"]
    if action == "record_reply":
        phone_review.require(body, current["review"])
        return "handled", {"event": "phone_reply"}, "用户登记已在手机回复，原通知已办结，未核验平台结果"
    if action == "return_reply":
        choice = current.get("assigned")
        if not choice or not choice.get("can_return", True):
            raise ValueError(STALE)
        phone_review.require(body, choice["review"])
        return "phone_returned", {"event": "phone_returned"}, "已核实手机未回复，原方案已作废，请重新生成并审核"
    choice = next((c for c in current.get("choices", []) if c["review"] == body["review"]), None)
    if not choice:
        raise ValueError(STALE)
    event = {"event": "phone_assigned", "phone": choice["phone"], "sequence": choice["sequence"]}
    return "phone_assigned", event, f"由手机 {choice['phone']} 人工回复，网页已暂停此条通知，结果不明时不要重复发送"


def handle(store, db, body):
    from . import message_review, messages
    from .shared_inbox import sources

    if set(body) != {"action", "message", "review"} or not isinstance(body["message"], str):
        raise ValueError("请在网页原通知核对手机回复")
    row = messages.lookup(store, db, body["message"])
    current = offer(store, db, row, sources(db, row))
    if not current:
        raise ValueError(STALE)
    check = current.get("assigned", {}).get("web_check")
    if body["action"] == "verify_reply":
        return phone_reply_checks.request(store, db, row, body, check)
    if check and check["state"] == "checking":
        raise ValueError("网页正在核对，请稍后刷新原通知")
    status, event, reason = _decision(body, current)
    if status == "phone_assigned" and row["status"] == "review_approved":
        from .phone_reply_drafts import bind
        bind(row, event)
    _protect(db, row, status)
    message_review.update(store, db, row, status, {**event, "actor": "operator"}, reason)
    return {"state": status, "message": row["id"]}

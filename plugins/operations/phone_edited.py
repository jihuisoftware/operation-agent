"""An assigned phone can ask for a read-only match without sending its actual reply."""
import hashlib
import json
import re

from . import phone_review, web_control
from .operator_memory import identity

STALE = "请用接手手机重新核对原评论、当前主题和账号"


def _source(db, row, event):
    return db.execute("""SELECT r.id,r.device,r.post,l.phone,l.sequence FROM directory.phone_comment_refs r
                       JOIN directory.phone_comment_labels l USING(id)
                       JOIN directory.web_comment_evidence e ON e.native=r.native AND r.post=e.post
                       WHERE e.message=? AND r.native=? AND r.topic=? AND r.slot=? AND r.principal=?
                       AND l.phone=? AND l.sequence=?""",
                      (row["id"], row["target"], row["topic"], row["slot"], row["account"],
                       event["phone"], event["sequence"])).fetchone()


def _stamp(store, db, row, ref, revision, version):
    return phone_review.stamp(store, db, "edited-reply", row["id"], revision, version,
                              web_control.revision(store, db), row["item"], tuple(ref))


def target(store, db, row, event, version):
    ref = _source(db, row, event)
    if ref and _stamp(store, db, row, ref, row["revision"], version) == event["binding"]:
        return event["binding"], ""
    return None


def _reserve(store, db, row, ref, previous, version, body):
    from . import message_review

    binding = _stamp(store, db, row, ref, row["revision"] + 1, version)
    event = dict(event="phone_edited", phone=ref["phone"], sequence=ref["sequence"], binding=binding)
    if "reserved" in previous:
        event.update(reserved=previous["reserved"], displayed=previous.get("displayed") is True)
    message_review.update(store, db, row, "phone_assigned", event, "已收到手机提供的实际回复摘要，网页不会发送")
    edited = {"salt": hashlib.sha256(body["event"].encode()).hexdigest(), "digest": body["reply_digest"]}
    plan = {"actions": ["reply"], "reply": "", "reason": "只读核对实际回复"}
    message_review.command_for(store, db, row, plan, True, phone_check=binding, edited=edited)


def _match(store, db, body, slot, principal, version):
    from . import messages, phone_reply_checks
    from .message_storage import message_id

    row = messages.lookup(store, db, message_id(slot, principal, "reply", body["comment"]))
    if row["status"] != "phone_assigned" or row["action_id"]:
        raise ValueError(STALE)
    previous = json.loads(row["history"])[-1]
    ref = _source(db, row, previous)
    if not ref or ref["device"] != body["device"] or ref["post"] != body["post"]:
        raise ValueError(STALE)
    current = phone_reply_checks.offer(store, db, row)
    if current and current["state"] == "checking":
        raise ValueError(STALE)
    check = identity("verify-edited", _stamp(store, db, row, ref, row["revision"], version),
                     body["event"], body["reply_digest"], current)
    if body["action"] == "reply_review":
        return {"check": check, "phone": ref["phone"], "sequence": ref["sequence"]}
    if check != body["check"]:
        raise ValueError(STALE)
    _reserve(store, db, row, ref, previous, version, body)
    return ref


def receive(store, db, body):
    from . import shared_inbox as inbox

    action = body["action"]
    fields = inbox._CONTEXT | inbox._REFERENCE | {"review", "reply_digest"}
    if action != "reply_review":
        fields.add("check")
    if (action not in ("receive", "receipt", "reply_review") or set(body) != fields
            or not all(isinstance(body[k], str) and re.fullmatch("[a-f0-9]{64}", body[k])
                       for k in fields & {"reply_digest", "check"})):
        raise ValueError(STALE)
    topic, slot, principal, version = inbox._authorize(store, db, body)
    phone_review.require(body, phone_review.stamp(store, db, "comment", principal, version))
    inbox._validate(body)
    if not body["comment"] or body["principal"] != principal or type(body["version"]) is not int or body["version"] != version:
        raise ValueError(STALE)
    event = inbox._digest(body["device"], body["event"])
    fingerprint = identity("edited", topic, slot, principal, body["post"], body["comment"],
                           body["reply_digest"], body.get("check"))
    saved = db.execute("""SELECT e.fingerprint,l.phone,l.sequence FROM directory.phone_comment_events e
                        LEFT JOIN directory.phone_comment_labels l ON l.id=e.ref WHERE e.event=?""", (event,)).fetchone()
    if saved:
        if saved["fingerprint"] != fingerprint:
            raise ValueError(STALE)
        if not saved["phone"]:
            return {"state": "withdrawn"}
        ref = saved
    else:
        if action == "receipt":
            return {"state": "unknown"}
        ref = _match(store, db, body, slot, principal, version)
        if action == "reply_review":
            return ref
        db.execute("INSERT INTO directory.phone_comment_events VALUES (?,?,?)", (event, fingerprint, ref["id"]))
    return {"state": "accepted", "phone": ref["phone"], "sequence": ref["sequence"]}

"""Single-use local display of a manually approved reply on its assigned source phone."""
import hashlib
import json
from time import time as now

from . import phone_review, web_control
from .interaction import authorization
from .lesson_privacy import sensitive
from .operator_memory import identity

CHANGED = "请重新核对原通知、回复审批和接手手机，不要重复发送"


def approval(row):
    from .message_review import review_record
    return identity(row["id"], row["account"], row["item"], review_record(row))


def bind(row, event):
    approved = json.loads(row["history"])[-1]
    if approved.get("event") == "approved" and approved.get("reply_source") == approval(row):
        event.update(reply_source=approved["reply_source"], assigned_revision=row["revision"] + 1)


def assignment_view(store, db, row, event, version):
    if event.get("event") == "phone_edited":
        return {"can_return": now() >= event.get("reserved", 0) + 120, "edited": True}
    if event.get("event") != "phone_preview":
        return {"preview_available": bool(_material(store, db, row, version))}
    # The phone can still accept or display the original bytes after a lost response.
    return {"previewed": True, "can_return": now() >= event["reserved"] + 120,
            "displayed": event.get("displayed") is True}


def _material(store, db, row, version, offset=0):
    from .message_review import review_record

    history = json.loads(row["history"])
    if len(history) <= offset:
        return None
    event = history[-1-offset]
    if (event.get("event") != "phone_assigned" or event.get("assigned_revision") != row["revision"] - offset
            or event.get("reply_source") != approval(row)):
        return None
    proposal = review_record(row)
    text = proposal.get("reply")
    if (proposal.get("version") != version or "reply" not in proposal.get("actions", [])
            or not isinstance(text, str) or not text.strip() or len(text) > 500 or sensitive(text)):
        return None
    ref = db.execute("""SELECT r.device,r.post FROM directory.phone_comment_refs r
                    JOIN directory.phone_comment_labels l ON l.id=r.id
                    JOIN directory.web_comment_evidence e ON e.message=? AND e.native=r.native AND e.post=r.post
                    WHERE r.topic=? AND r.slot=? AND r.principal=? AND r.native=? AND r.native!=''
                    AND l.phone=? AND l.sequence=?""",
                     (row["id"], row["topic"], row["slot"], row["account"], row["target"],
                      event["phone"], event["sequence"])).fetchone()
    if not ref:
        return None
    revision = phone_review.stamp(store, db, "assigned-reply", version, row["id"], event,
                                  web_control.revision(store, db), ref["post"], ref["device"])
    title = f'小红书 · 账号 {row["account"]} · 评论 {row["target"]}'
    card = dict(id=row["id"], revision=revision, title=title, phone=event["phone"],
                sequence=event["sequence"], post=ref["post"], comment=row["target"])
    return card, text, ref["device"]


def displayed_reply(store, db, row, version):
    # The ninety-second screen need not still be open for a subsequent web check.
    history = json.loads(row["history"])
    if len(history) < 3 or history[-1].get("displayed") is not True or history[-1]["event"] != "phone_preview":
        return None
    material = _material(store, db, row, version, 2)
    if material and identity(material[0]["revision"]) == history[-2].get("display_revision"):
        return material
    return None


def _display(store, db, row, version):
    history = json.loads(row["history"])
    if not history or history[-1].get("event") != "phone_preview":
        return None
    displayed = history[-1].get("displayed") is True
    offset = 2 if displayed else 1
    receipt = history[-offset]
    if not receipt.get("display_proof") or not 0 <= now() - receipt["reserved"] < 120:
        return None
    material = _material(store, db, row, version, offset)
    if not material or identity(material[0]["revision"]) != receipt["display_revision"]:
        return None
    return material[0], receipt, displayed


def _proof(body, digest):
    return identity("reply-display", body["id"], body["revision"], body["device"], body["event"], digest)


def _confirm(store, db, row, version, body):
    from . import message_review

    current = _display(store, db, row, version)
    if not current:
        raise ValueError(CHANGED)
    card, receipt, displayed = current
    if (card["revision"] != body["revision"] or len(body["digest"]) != 64
            or receipt["display_proof"] != _proof(body, body["digest"])):
        raise ValueError(CHANGED)
    if body["action"] == "reply_probe":
        return {"state": "displayed" if displayed else "pending", "title": card["title"], "topic": store.scope["name"]}
    if not displayed:
        event = dict(event="phone_preview", text="已核对显示回执", phone=card["phone"], sequence=card["sequence"],
                     reserved=receipt["reserved"], displayed=True)
        message_review.update(store, db, row, "phone_assigned", event, "已核对手机显示回执，平台回复结果仍需人工核对")
    return {"state": "displayed"}


def _release(store, db, row, body, material):
    from . import message_review

    card, text, device = material
    if body["device"] != device or body["revision"] != card["revision"]:
        raise ValueError(CHANGED)
    review = identity("reply-preview", card, body["event"], device)
    data = (card["title"] + "\n" + text).encode()
    if body["action"] == "reply_prepare":
        return dict(title=card["title"], topic=store.scope["name"], bytes=len(data), review=review, receipt=True)
    phone_review.require(body, review)
    # A lost response may be reconciled against the original display, never by sending it again.
    event = dict(event="phone_preview", text="已登记传送请求", phone=card["phone"], sequence=card["sequence"], reserved=now(),
                 display_proof=_proof(body, hashlib.sha256(data).hexdigest()), display_revision=identity(card["revision"]))
    message_review.update(store, db, row, "phone_assigned", event, "已登记手机预览请求，显示和回复结果请在原手机核对")
    return dict(title=card["title"], body=text)


def preview(store, db, body, policy, version):
    from .shared_inbox import _live_owner

    listing = body["action"] == "reply_list"
    if not db.execute("SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'").fetchone():
        if listing:
            return {"items": []}
        raise ValueError(CHANGED)
    topic, slot, principal, _ = _live_owner(store, db)
    if not policy["allowed"]["reply"] and listing:
        return {"items": []}
    authorization.require(policy, "reply", writing=True, manual=True, approval=True)
    where = "" if listing else " AND id=?"
    args = (topic, slot, principal) if listing else (topic, slot, principal, body["id"])
    rows = db.execute("""SELECT * FROM directory.inbound_messages WHERE topic=? AND slot=? AND account=?
                      AND kind='reply' AND status='phone_assigned' AND action_id=''""" + where + " ORDER BY updated DESC", args)
    items, pending = [], []
    for row in rows:
        if body["action"] in ("reply_probe", "reply_receipt"):
            return _confirm(store, db, row, version, body)
        material = _material(store, db, row, version)
        if material and not listing:
            return _release(store, db, row, body, material)
        if material:
            items.append(material[0])
        elif listing:
            display = _display(store, db, row, version)
            if display and not display[2]:
                pending.append(display[0])
    if not listing:
        raise ValueError(CHANGED)
    return {"items": items, "pending": pending}

"""Single-use local display of a manually approved reply on its assigned source phone."""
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
    if event.get("event") != "phone_preview":
        return {"preview_available": bool(_material(store, db, row, version))}
    # The phone can still accept or display the original bytes after a lost response.
    return {"previewed": True, "can_return": now() >= event["reserved"] + 120}


def _material(store, db, row, version):
    from .message_review import review_record

    event = json.loads(row["history"])[-1]
    if (event.get("event") != "phone_assigned" or event.get("assigned_revision") != row["revision"]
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


def preview(store, db, body, policy, version):
    from . import message_review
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
    items = []
    for row in rows:
        material = _material(store, db, row, version)
        if not material:
            continue
        card, text, device = material
        if listing:
            items.append(card)
            continue
        if body["device"] != device or body["revision"] != card["revision"]:
            raise ValueError(CHANGED)
        review = identity("reply-preview", card, body["event"], device)
        if body["action"] == "reply_prepare":
            return dict(title=card["title"], topic=store.scope["name"], bytes=len((card["title"] + "\n" + text).encode()),
                        review=review)
        phone_review.require(body, review)
        # Reserve before returning any bytes. A lost display receipt must not reopen delivery.
        event = dict(event="phone_preview", phone=card["phone"], sequence=card["sequence"], reserved=now())
        message_review.update(store, db, row, "phone_assigned", event, "已登记手机预览请求，显示和回复结果请在原手机核对")
        return dict(title=card["title"], body=text)
    if not listing:
        raise ValueError(CHANGED)
    return {"items": items}

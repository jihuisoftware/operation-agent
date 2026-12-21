"""Project only the explicitly selected draft's title and plain text for local preview."""

import json
import re

from . import business_run, draft_feedback, phone_review, web_control
from .content_library import FILTERS, JOIN
from .content_release import fingerprint
from .lesson_privacy import sensitive
from .manual_platforms import selected_topic

FIELDS = {"action", "account", "epoch", "id", "revision", "event", "device"}
CHANGED = "稿件、主题或设备状态已变化，请刷新后重新核对"
EXTRA = {
    "prepare": set(), "trial_prepare": set(), "reply_prepare": set(),
    "read": {"review"}, "trial_read": {"review"}, "reply_read": {"review"},
    "reply_probe": {"digest"}, "reply_receipt": {"digest"},
    **{action: draft_feedback.FIELDS for action in draft_feedback.ACTIONS},
}


def _validate(body):
    action = body.get("action")
    if action in ("trial_list", "trial_clear", "reply_list"):
        fields = {"epoch", "account", "action"}
        if action == "trial_clear":
            fields.update(("id", "revision"))
        if (set(body) != fields or type(body["epoch"]) is not int
                or any(not isinstance(body[k], str) for k in fields - {"epoch"})):
            raise ValueError(CHANGED)
        return
    if not isinstance(action, str) or action not in EXTRA:
        raise ValueError(CHANGED)
    if (set(body) != FIELDS | EXTRA[action]
            or type(body["epoch"]) is not int
            or any(not isinstance(body[k], str) for k in body.keys() - {"epoch"})
            or not 1 <= len(body["id"]) <= 160 or not body["id"].isprintable()
            or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", body["event"])
            or not all(re.fullmatch(r"[0-9a-f]{64}", body[k]) for k in ("device", "revision"))):
        raise ValueError(CHANGED)


def _text(db, body):
    row = db.execute("SELECT c.data,json_extract(r.data,'$.revision') " + JOIN +
                     " AND c.id=? AND " + FILTERS["drafts"], (body["id"],)).fetchone()
    if not row:
        raise ValueError(CHANGED)
    draft = json.loads(row[0])
    if (draft.get("debug_id") or draft.get("visibility", "public") != "public"
            or fingerprint(draft) != body["revision"]):
        raise ValueError(CHANGED)
    return (*public_text(draft), (draft.get("review_control_revision", 0), row[1]))


def public_text(draft):
    title, text = draft.get("title"), draft.get("body")
    if (not isinstance(title, str) or not title.strip() or not title.isprintable()
            or len(title.encode("utf-16-le")) > 400 or not isinstance(text, str) or not text.strip()):
        raise ValueError("请先核对稿件标题和正文")
    plain = title + "\n" + text
    size = len(plain.encode("utf-8"))
    if size > 24576 or sensitive(plain):
        raise ValueError("内容过长或含敏感标记，不能在手机预览")
    return title, text, size


def handle(store, body):
    _validate(body)
    scope = store.scope
    with store.connection() as db:
        writes = ("feedback", "trial_read", "trial_clear", "reply_read", "reply_receipt")
        db.execute("BEGIN IMMEDIATE" if body["action"] in writes else "BEGIN")
        version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        policy = json.loads(raw)
        if (not store.workspace or not business_run.active(store, db) or not selected_topic(store, db)
                or body["account"] != scope["account"] or body["epoch"] != scope["run_epoch"]
                or policy["paused"] or web_control.block_reason(db)):
            raise ValueError(CHANGED)
        if body["action"].startswith("reply_"):
            from .phone_reply_drafts import preview
            return preview(store, db, body, policy, version)
        if body["action"].startswith("trial_"):
            from .phone_trials import handoff
            return handoff(store, db, body, policy, version)
        title, text, size, control = _text(db, body)
        review = phone_review.stamp(store, db, "draft", version, body["id"], body["revision"],
                                    body["event"], body["device"], control)
        if body["action"] == "prepare":
            return {"topic": scope["name"], "title": title, "bytes": size, "review": review}
        phone_review.require(body, review)
        if body["action"] in draft_feedback.ACTIONS:
            return draft_feedback.receive(db, body, title, text)
        return {"title": title, "body": text}

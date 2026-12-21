"""XHS public comment references. Only the existing web inbox owns actionable messages."""

import hashlib
import json
import re
import time
import uuid

from . import comment_comparison, comment_labels, phone_review
from .policy import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_comment_evidence(
 message TEXT PRIMARY KEY, post TEXT NOT NULL, native TEXT NOT NULL, received TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS phone_comment_refs(
 id TEXT PRIMARY KEY, topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
 slot TEXT NOT NULL, principal TEXT NOT NULL, device TEXT NOT NULL,
 post TEXT NOT NULL, native TEXT NOT NULL, received TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS phone_comment_source
 ON phone_comment_refs(topic,slot,principal,device,post,native) WHERE native!='';
CREATE INDEX IF NOT EXISTS phone_comment_target ON phone_comment_refs(topic,slot,principal,native);
CREATE TABLE IF NOT EXISTS phone_comment_events(
 event TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, ref TEXT NOT NULL);
""" + comment_labels.SCHEMA + comment_comparison.SCHEMA

_CONTEXT = {"action", "account", "epoch"}
_REFERENCE = {"version", "principal", "device", "event", "post", "comment"}
_NATIVE = re.compile("[A-Za-z0-9_-]{1,80}")
_KEY = re.compile("[a-f0-9]{64}")


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _native(value):
    return isinstance(value, str) and bool(_NATIVE.fullmatch(value))


def web(store, db, kind, ident, item, topic):
    """Do not treat a notification id, legacy fallback, or text alias as a comment id."""
    if not store.workspace or kind != "reply" or topic != store.scope["id"]:
        return
    post, native = item.get("note_id"), item.get("comment_id")
    old = db.execute("SELECT post,native FROM directory.web_comment_evidence WHERE message=?", (ident,)).fetchone()
    proven = _native(native) and _native(post) and native == item.get("notification_key") == item["id"]
    if old and (not proven or tuple(old) != (post, native)):
        from .messages import Conflict
        raise Conflict("原评论或笔记标识已变化，已停止更新，请在平台核对")
    if not proven:
        return
    db.execute("INSERT OR IGNORE INTO directory.web_comment_evidence VALUES (?,?,?,?)",
               (ident, post, native, now_iso()))


def _login(db, slot, principal):
    row = db.execute("""SELECT record FROM directory.account_logins
                     WHERE account_id=? AND platform='xiaohongshu'""", (slot,)).fetchone()
    login = json.loads(row[0]) if row else {}
    if login.get("state") == "logged_in" and login.get("account_id") == principal:
        return login
    return None


def _owner(store, db):
    row = db.execute("""SELECT b.account,a.identity FROM directory.businesses b
                     JOIN directory.accounts a ON a.id=b.account WHERE b.id=?""",
                     (store.scope["business_id"],)).fetchone()
    if not row or row["account"] != store.scope["account"] or not row["identity"]:
        raise ValueError("请先在运营平台检查小红书登录账号")
    login = _login(db, row["account"], row["identity"])
    if not login:
        raise ValueError("请先在运营平台检查小红书登录账号")
    return (store.scope["id"], row["account"], row["identity"]), login


def _live_owner(store, db):
    from .business_run import active
    from .interaction.authorization import live
    from .manual_platforms import selected_topic
    from .web_control import block_reason

    (topic, slot, principal), login = _owner(store, db)
    if not active(store, db) or not selected_topic(store, db) or block_reason(db):
        raise ValueError("当前业务、接管状态或账号已变化")
    live(db, "reply")
    version, policy = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    expected = json.loads(policy).get("account_id")
    checked = login.get("checked", 0)
    now = time.time()
    if not now - 900 < checked <= now or (expected and expected != principal):
        raise ValueError("请在运营平台重新检查小红书登录账号")
    return topic, slot, principal, version


def _authorize(store, db, body):
    topic, slot, principal, version = _live_owner(store, db)
    if body["account"] != slot or type(body["epoch"]) is not int or body["epoch"] != store.scope["run_epoch"]:
        raise ValueError("当前业务、接管状态或账号已变化")
    return topic, slot, principal, version


def _validate(body):
    if (not _native(body["post"]) or not _native(body["principal"])
            or (body["comment"] != "" and not _native(body["comment"]))
            or not isinstance(body["device"], str) or not _KEY.fullmatch(body["device"])
            or not isinstance(body["event"], str) or len(body["event"]) != 36
            or str(uuid.UUID(body["event"])) != body["event"]):
        raise ValueError("只接受公开笔记和评论标识")


def _reference(db, topic, slot, principal, body):
    post, native, device = body["post"], body["comment"], body["device"]
    event = _digest(device, body["event"])
    fingerprint = _digest(topic, slot, principal, post, native)
    previous = db.execute("SELECT fingerprint,ref FROM directory.phone_comment_events WHERE event=?", (event,)).fetchone()
    if previous:
        if previous["fingerprint"] != fingerprint:
            raise ValueError("同一分享记录的账号或目标已变化")
        return previous["ref"]
    if body["action"] == "receipt":
        # An earlier share of the same comment cannot prove this event arrived.
        return None
    params = (topic, slot, principal, device, post, native)
    existing = db.execute("""SELECT id FROM directory.phone_comment_refs
                          WHERE topic=? AND slot=? AND principal=? AND device=? AND post=? AND native=? AND native!=''""",
                          params).fetchone()
    identity = existing["id"] if existing else uuid.uuid4().hex
    if not existing:
        db.execute("INSERT INTO directory.phone_comment_refs VALUES (?,?,?,?,?,?,?,?)",
                   (identity, *params, now_iso()))
    # Retain only a replay fence after explicit withdrawal, never the phone's original event id.
    db.execute("INSERT INTO directory.phone_comment_events VALUES (?,?,?)", (event, fingerprint, identity))
    return identity


def _view(db, row, *, handling=False):
    from .message_storage import message_id

    result = {key: row[key] for key in ("id", "post", "received")}
    result.update(comment=row["native"], state="manual", **comment_labels.display(row))
    if not row["native"]:
        return result
    identity = message_id(row["slot"], row["principal"], "reply", row["native"])
    match = db.execute("""SELECT e.post,m.status,m.action_id,json_extract(m.history,'$[#-1].event') AS event
                       FROM directory.web_comment_evidence e
                       JOIN directory.inbound_messages m ON m.id=e.message
                       WHERE e.message=? AND e.native=? AND m.topic=? AND m.kind='reply'
                       AND m.slot=? AND m.account=?""",
                       (identity, row["native"], row["topic"], row["slot"], row["principal"])).fetchone()
    if not match:
        result["state"] = "waiting"
    elif match["post"] != row["post"]:
        result["state"] = "conflict"
    else:
        result.update(state="linked", message=identity)
        if handling and match["status"] == "handled":
            result["reply_state"] = "phone" if match["event"] == "phone_reply" else "done"
        elif handling and (match["action_id"] or match["status"] in ("review_queued", "review_verify")):
            result["reply_state"] = "check"
    return result


def reply_offer(store, db, row, observations):
    from . import web_control

    # Only a native web comment can be closed. A hand-matched hint is not a source.
    if (row["kind"] != "reply" or row["action_id"] or row["phone_recheck"]
            or row["status"] not in ("auto", "manual", "working", "review_generate", "review_pending",
                                     "review_approved", "needs_answer")
            or not any(item["surface"] == "android" for item in observations)):
        return None
    try:
        topic, slot, principal, version = _live_owner(store, db)
    except ValueError:
        return None
    if (row["topic"], row["slot"], row["account"]) != (topic, slot, principal):
        return None
    evidence = db.execute("SELECT post,native FROM directory.web_comment_evidence WHERE message=?",
                          (row["id"],)).fetchone()
    if not evidence or evidence["native"] != row["target"] or not json.loads(row["item"]).get("text"):
        return None
    review = phone_review.stamp(store, db, "phone-reply", principal, version, web_control.revision(store, db),
                                row["id"], row["revision"], row["status"], row["item"], *evidence, observations)
    return {"post": evidence["post"], "comment": evidence["native"], "review": review}


def _record_reply(store, db, body):
    from . import message_review, messages

    if set(body) != {"action", "message", "review"} or not isinstance(body["message"], str):
        raise ValueError("请在网页原通知核对手机回复")
    row = messages.lookup(store, db, body["message"])
    offer = reply_offer(store, db, row, sources(db, row))
    if not offer:
        raise ValueError("原通知已变化或需要核验，请刷新并核对平台结果")
    phone_review.require(body, offer["review"])
    reason = "用户登记已在手机回复，原通知已办结，未核验平台结果"
    message_review.update(store, db, row, "handled", {"event": "phone_reply", "actor": "operator"}, reason)
    return {"state": "handled", "message": row["id"]}


def _withdraw(store, db, body):
    # Pre-numbering desktops send only the reference ID. The current dialog
    # also binds its confirmation to the selection and login that displayed it.
    if (set(body) not in ({"action", "id"}, {"action", "id", "review"})
            or not isinstance(body["id"], str) or not re.fullmatch("[a-f0-9]{32}", body["id"])):
        raise ValueError("手机线索编号无效")
    keys, _ = _owner(store, db)
    if "review" in body:
        phone_review.require(body, phone_review.stamp(store, db, "withdraw-comment", *keys))
    db.execute("""DELETE FROM directory.phone_comment_refs
               WHERE topic=? AND slot=? AND principal=? AND id=?""", (*keys, body["id"]))
    return {"state": "withdrawn"}


def _comparison_scope(store, db, keys):
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    return phone_review.stamp(store, db, "compare-comment", *keys, version)


def handle(store, body):
    from .message_storage import initialize
    action = body.get("action")
    if action != "receipt":
        initialize(store)
    with store.connection() as db:
        db.execute("BEGIN" if action in ("receipt", "compare_options") else "BEGIN IMMEDIATE")
        if action == "record_reply":
            return _record_reply(store, db, body)
        if action in comment_comparison.ACTIONS:
            if action == "clear_comparison":
                keys, _ = _owner(store, db)
            else:
                keys = _live_owner(store, db)[:3]
            scope = _comparison_scope(store, db, keys)
            return comment_comparison.handle(db, body, keys, scope)
        if action == "withdraw":
            return _withdraw(store, db, body)
        fields = _CONTEXT if action == "prepare" else _CONTEXT | _REFERENCE | {"review"}
        if action not in ("prepare", "receive", "receipt") or set(body) != fields:
            raise ValueError("分享操作或字段无效")
        topic, slot, principal, version = _authorize(store, db, body)
        review = phone_review.stamp(store, db, "comment", principal, version)
        if action == "prepare":
            return {"principal": principal, "version": version, "review": review, "numbered": True}
        phone_review.require(body, review)
        _validate(body)
        if body["principal"] != principal or type(body["version"]) is not int or body["version"] != version:
            raise ValueError("收件账号或运营计划已变化")
        identity = _reference(db, topic, slot, principal, body)
        if identity is None:
            return {"state": "unknown"}
        row = db.execute("""SELECT r.*,l.phone,l.sequence FROM directory.phone_comment_refs r
                          JOIN directory.phone_comment_labels l USING(id)
                          WHERE r.id=? AND r.topic=? AND r.slot=? AND r.principal=? AND r.device=?""",
                         (identity, topic, slot, principal, body["device"])).fetchone()
        if not row:
            return {"state": "withdrawn"}
        result = _view(db, row)
        if action == "receipt":
            return {key: result[key] for key in ("state", "phone", "sequence")}
        return result


def listing(store, before=0):
    from .message_storage import initialize

    if not 0 <= before < 2**63:
        raise ValueError("手机线索页码无效")
    initialize(store)
    with store.connection() as db:
        db.execute("BEGIN")
        keys, _ = _owner(store, db)
        rows = db.execute("""SELECT r.rowid AS cursor,r.*,l.phone,l.sequence,c.generation,
                          c.message AS checked_message,c.evidence FROM directory.phone_comment_refs r
                          JOIN directory.phone_comment_labels l USING(id)
                          LEFT JOIN directory.phone_comment_checks c ON c.ref=r.id
                          WHERE topic=? AND slot=? AND principal=? AND (?=0 OR r.rowid<?)
                          ORDER BY r.rowid DESC LIMIT 31""", (*keys, before, before)).fetchall()
        items = [_view(db, row, handling=True) for row in rows[:30]]
        scope = _comparison_scope(store, db, keys)
        for row, item in zip(rows, items):
            if not row["native"]:
                item["comparison"] = comment_comparison.describe(db, scope, row)
        return {"items": items, "next": rows[29]["cursor"] if len(rows) > 30 else None,
                "review": phone_review.stamp(store, db, "withdraw-comment", *keys)}


def sources(db, row):
    evidence = db.execute("SELECT * FROM directory.web_comment_evidence WHERE message=?", (row["id"],)).fetchone()
    if not evidence or not _login(db, row["slot"], row["account"]):
        return []
    mobile = db.execute("""SELECT r.received,l.phone,l.sequence FROM directory.phone_comment_refs r
                        JOIN directory.phone_comment_labels l USING(id)
                        WHERE topic=? AND slot=? AND principal=? AND post=? AND native=? ORDER BY r.rowid""",
                        (row["topic"], row["slot"], row["account"], evidence["post"], evidence["native"]))
    return [{"surface": "web", "received": evidence["received"]},
            *({"surface": "android", "received": entry["received"], **comment_labels.display(entry)} for entry in mobile)]

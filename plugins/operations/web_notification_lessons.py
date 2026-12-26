"""Operator-reviewed comment lists on registered sites. No navigation or sending."""
import hashlib
import json
import re
import time
from uuid import uuid4

from . import web_lessons
from .lesson_privacy import sensitive

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_notification_lessons(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    account TEXT NOT NULL, site TEXT NOT NULL, principal TEXT NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(topic,account,site,principal));
CREATE TRIGGER IF NOT EXISTS erase_purged_web_notifications AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM web_notification_lessons WHERE topic=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS manual_inbox_selection BEFORE INSERT ON preferences
WHEN NEW.id='pull_platforms' AND NOT EXISTS(
    SELECT 1 FROM preferences WHERE id=NEW.id AND data IS NEW.data
) BEGIN
    INSERT INTO agent_revisions VALUES ('inbox_selection', 'manual', 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
"""
CHANGES = ("adopt", "verify", "restore", "forget")
STALE = "页面、评论或接收范围已变化，请重新识别"
INVALID = "仅支持已添加网站的评论通知列表"


def _validate(body):
    action = body.get("action")
    if action not in (*CHANGES, "inspect", "prepare", "seal", "receive"):
        raise ValueError(INVALID)
    keys = web_lessons.FIELDS if action == "inspect" else web_lessons.FIELDS | {"review", "issued"}
    if action == "seal":
        keys = keys | {"fingerprint"}
    if action == "receive":
        keys = keys | {"rows"}
    if set(body) != keys or not web_lessons.valid_binding(body):
        raise ValueError(INVALID)
    rule = body["rule"]
    if (not isinstance(rule, dict) or set(rule) != {"path_digest", "list", "body", "marker"}
            or not web_lessons.fingerprint(rule["path_digest"]) or rule["list"] not in ("ul", "ol", "list")
            or rule["marker"] not in ("comment", "id", "notification") or rule["body"] not in ("p", "marked")):
        raise ValueError(INVALID)


def _review(body, stamp, state, issued, step="inspect", fingerprint=None):
    from .web_automation import digest

    fields = {key: body[key] for key in web_lessons.FIELDS - {"action"}}
    return digest(["notification-lesson", step, stamp, issued, fields, state, fingerprint])


def _rows(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise ValueError("请确认 1 到 30 条可见评论")
    seen = set()
    for pair in rows:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
            raise ValueError(INVALID)
        ident, text = pair
        if (not re.fullmatch("[a-zA-Z0-9_-]{1,96}", ident) or ident in seen
                or not 1 <= len(text) <= 2000 or text.strip() != text or sensitive(text, keyword=True)):
            raise ValueError("评论标识重复、正文无效或可能包含敏感内容，请在平台核对")
        seen.add(ident)
    # Arrays of strings have identical compact JSON encodings in the desktop and here.
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _check(body, stamp, state, now):
    issued = body["issued"]
    if type(issued) is not int or not 0 <= now - issued < 90:
        raise ValueError(STALE)
    action = body["action"]
    step = {"seal": "prepare", "receive": "seal"}.get(action, "inspect")
    fingerprint = _rows(body["rows"]) if action == "receive" else None
    if body["review"] != _review(body, stamp, state, issued, step, fingerprint):
        raise ValueError(STALE)


def _save(db, key, state):
    state["revision"] = uuid4().hex
    db.execute("INSERT OR REPLACE INTO directory.web_notification_lessons VALUES (?,?,?,?,?)",
               (*key, json.dumps(state)))


def _access(store, db, policy, site, account):
    from . import execution_pause, messages, site_notifications
    from .policy import notification_sources

    if not policy["enabled"] or policy["paused"] or not policy["modules"]["dm"] or "reply" not in notification_sources(policy):
        raise ValueError("请先启用当前主题，在日常操作中开启接收评论")
    execution_pause.guard(store, web=True, db=db)
    scope = site_notifications.binding(store, db, site)
    if scope["identity"] != account:
        raise ValueError("当前网站账号与已检查登录的账号不一致")
    messages.check_notification_identity(db, site, store.scope["account"], account)
    return scope["name"]


def _receive(store, db, site, name, account, policy, rows):
    from . import messages, site_notifications
    from .policy import local_day

    entries = [{"id": ident, "text": text} for ident, text in rows]
    result = {"notification_platform": site, "platform_identity": account, "groups": {"reply": entries}}
    _, groups = site_notifications.normalize(result, site, ["reply"], name)
    return messages.record_reviewed_comments(store, db, site, account, groups["reply"], local_day(policy))


def handle(store, body):
    from .session_authority import revision
    _validate(body)
    action = body["action"]
    if action == "receive":
        from .message_storage import initialize
        initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        key, account, policy, stamp = web_lessons.scope_for(store, db, body, "reply")
        stamp.append(revision(db, "inbox_selection", "manual"))
        row = db.execute("SELECT data FROM directory.web_notification_lessons WHERE " + web_lessons.KEY, key).fetchone()
        state = json.loads(row[0]) if row else {}
        now = int(time.time())
        if action != "inspect":
            _check(body, stamp, state, now)
        if action in CHANGES:
            state = web_lessons.change(state, body)
            _save(db, key, state)
        if action in ("prepare", "seal", "receive"):
            if not web_lessons.matches(state, body["rule"]):
                raise ValueError("请先在当前网站完成两次独立验证")
            name = _access(store, db, policy, body["site"], account)
            if action == "receive":
                result = _receive(store, db, body["site"], name, account, policy, body["rows"])
                _save(db, key, state)
                return result
            fingerprint = body.get("fingerprint")
            if action == "seal" and not web_lessons.fingerprint(fingerprint):
                raise ValueError(STALE)
            return {"issued": body["issued"], "review": _review(body, stamp, state, body["issued"], action, fingerprint)}
        view = {k: state[k] for k in ("version", "rule", "passes", "blocked", "previous") if k in state}
        return {"state": view or None, "seen": body["sample"] in state.get("samples", []),
                "matches": state.get("rule") == body["rule"], "issued": now, "review": _review(body, stamp, state, now)}

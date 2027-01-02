"""Operator-reviewed comment lists on registered sites. No navigation or sending."""
import re
import time

from . import site_answers, web_lessons, web_notification_library as library, web_notification_sections as sections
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
""" + sections.SCHEMA + site_answers.SCHEMA
CHANGES = ("adopt", "verify", "restore", "forget")
STALE = "页面、评论或接收范围已变化，请重新识别"
INVALID = sections.INVALID


def _validate(body):
    from .site_comment_origin import FIELDS
    action = body.get("action")
    if action in library.RULES.actions:
        return library.RULES.validate(body)
    if action not in (*CHANGES, *FIELDS, "choices", "locate", "inspect", "prepare", "seal", "receive", "receipt"):
        raise ValueError(INVALID)
    keys = web_lessons.FIELDS if action in ("inspect", "choices") else web_lessons.FIELDS | {"review", "issued"}
    if action == "seal":
        keys = keys | {"fingerprint"}
    if action == "receive":
        keys = keys | {"rows"}
    if action in FIELDS:
        keys = keys | FIELDS[action]
    if set(body) != keys or not web_lessons.valid_binding(body):
        raise ValueError(INVALID)
    sections.validate(body)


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
    from .site_comment_origin import compact
    return compact(rows)


def _receipt_key(body, stamp):
    # Bind the original seal to the live account and page without retaining
    # a usable proof, comment identifiers, fingerprints or comment text.
    if not web_lessons.fingerprint(body["review"]):
        raise ValueError(STALE)
    return _review(body, stamp, None, body["issued"], "received", body["review"])


def _check(body, stamp, state, now):
    issued = body["issued"]
    if type(issued) is not int or not 0 <= now - issued < 90:
        raise ValueError(STALE)
    action = body["action"]
    if action == "receipt":
        if state.get("receipt", {}).get("key") != _receipt_key(body, stamp):
            raise ValueError(STALE)
        return
    step = {"seal": "prepare", "receive": "seal"}.get(action, "inspect")
    fingerprint = _rows(body["rows"]) if action == "receive" else None
    if body["review"] != _review(body, stamp, state, issued, step, fingerprint):
        raise ValueError(STALE)


def comment_access(store, db, policy, site, account):
    from . import messages, site_notifications
    from .policy import notification_sources

    if not policy["enabled"] or policy["paused"] or not policy["modules"]["dm"] or "reply" not in notification_sources(policy):
        raise ValueError("请先启用当前主题，在日常操作中开启接收评论")
    scope = site_notifications.binding(store, db, site)
    if scope["identity"] != account:
        raise ValueError("当前网站账号与已检查登录的账号不一致")
    messages.check_notification_identity(db, site, store.scope["account"], account)
    return scope["name"]


def _receive(store, db, site, name, account, policy, body):
    from . import messages, site_notifications, site_comment_origin
    from .policy import local_day

    rows = body["rows"]
    entries = [{"id": ident, "text": text} for ident, text in rows]
    result = {"notification_platform": site, "platform_identity": account, "groups": {"reply": entries}}
    _, groups = site_notifications.normalize(result, site, ["reply"], name)
    site_comment_origin.remember(body["rule"], rows, groups["reply"])
    return messages.record_reviewed_comments(store, db, site, account, groups["reply"], local_day(policy))


def _view(body, stamp, state, legacy, now):
    from .web_lesson_versions import changes

    result = {"state": web_lessons.public_state(state), "seen": body["sample"] in state.get("samples", []),
            "matches": state.get("rule") == body["rule"], "issued": now, "legacy": bool(legacy),
            "review": _review(body, stamp, state, now)}
    if state.get("rule") and not result["matches"] and not state.get("blocked"):
        result["pending_changes"] = changes(state["rule"], body["rule"])
    return result


def _inspect(db, key, body, stamp, now):
    state, legacy = sections.load(db, key, body["rule"])
    return _view(body, [*stamp, legacy], state, legacy, now)


def _act(store, db, key, account, policy, body, stamp, now):
    from . import site_comment_origin
    action, rule = body["action"], body["rule"]
    state, legacy = sections.load(db, key, rule)
    _check(body, [*stamp, legacy], state, now)
    if action == "locate":
        return {"ok": True}
    if action in CHANGES:
        state = web_lessons.change(state, body)
        sections.save(db, key, rule, state, legacy)
        return _view(body, [*stamp, None], state, None, now)
    if not web_lessons.matches(state, rule):
        raise ValueError("请先在当前网站完成两次独立验证")
    if action == "receipt":
        comment_access(store, db, policy, body["site"], account)
        return {key: state["receipt"][key] for key in ("added", "skipped")}
    from .execution_pause import guard
    guard(store, web=True, db=db)
    name = comment_access(store, db, policy, body["site"], account)
    if action in site_comment_origin.FIELDS:
        return site_comment_origin.handle(store,db,body)
    if action == "receive":
        result = _receive(store, db, body["site"], name, account, policy, body)
        state["receipt"] = dict(key=_receipt_key(body, [*stamp, None]), **result)
        sections.save(db, key, rule, state, legacy)
        return result
    fingerprint = body.get("fingerprint")
    if action == "seal" and not web_lessons.fingerprint(fingerprint):
        raise ValueError(STALE)
    review = _review(body, [*stamp, legacy], state, body["issued"], action, fingerprint)
    return {"issued": body["issued"], "review": review}


def handle(store, body):
    from .session_authority import revision
    _validate(body)
    action = body["action"]
    if action == "receive":
        from .message_storage import initialize
        initialize(store)
    with store.connection() as db:
        db.execute("BEGIN" if action == "receipt" else "BEGIN IMMEDIATE")
        key, account, policy, stamp = web_lessons.scope_for(store, db, body, "reply")
        stamp.append(revision(db, "inbox_selection", "manual"))
        now = int(time.time())
        if action in library.RULES.actions:
            return library.handle(db, key, body, stamp, now)
        if action == "choices":
            return {"choices": [_inspect(db, key, {**body, "rule": rule}, stamp, now) for rule in body["rule"]]}
        if action == "inspect":
            return _inspect(db, key, body, stamp, now)
        return _act(store, db, key, account, policy, body, stamp, now)

"""Validate the held page and scope for field lessons and separately confirmed transfers."""
import json
import re
import time
from uuid import uuid4

from . import web_draft_checks, web_draft_discrepancies, web_draft_evidence, web_draft_history, web_draft_lookup
from . import web_draft_reviews, web_draft_transfer, web_lessons
from .web_lesson_library import LessonLibrary
from .web_lessons import FIELDS, STALE

SCHEMA = web_draft_transfer.SCHEMA + web_draft_checks.SCHEMA + web_draft_evidence.SCHEMA + web_draft_reviews.SCHEMA + """
CREATE TABLE IF NOT EXISTS web_draft_lessons(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    account TEXT NOT NULL, site TEXT NOT NULL, principal TEXT NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(topic,account,site,principal));
CREATE TRIGGER IF NOT EXISTS erase_purged_web_drafts AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM web_draft_lessons WHERE topic=NEW.id;
END;
"""
PATHS = ("/drafts/new", "/draft/new", "/articles/new", "/posts/new")
LIBRARY = LessonLibrary("draft-library", "pause_draft", "erase_draft", "restore_draft", "草稿规则或当前账号已变化，请重新查看")


def _route(rule):
    base = {"path", "title", "body", "order"}
    if rule.get("title") == "semantic" or rule.get("body") == "semantic":
        stamp = rule.get("field_digest")
        if not isinstance(stamp, str) or not re.fullmatch("[a-f0-9]{64}", stamp):
            return False
        base.add("field_digest")
    if rule.get("path") in PATHS:
        return set(rule) == base
    return (set(rule) == base | {"intent", "path_digest"} and rule["path"] == "learned"
            and rule["intent"] in ("article", "post", "draft") and isinstance(rule["path_digest"], str)
            and re.fullmatch("[a-f0-9]{64}", rule["path_digest"]))


def _keys(action):
    if action == "entries":
        return FIELDS - {"rule"}
    if action == "inspect":
        return FIELDS
    if action == "lookup":
        return FIELDS | {"review", "issued", "query", "before"}
    if action in ("adopt", "verify", "forget", "restore", "compare", "locate"):
        return FIELDS | {"review", "issued"}
    if isinstance(action, str) and action in web_draft_transfer.EXTRA:
        return FIELDS | {"review", "issued"} | web_draft_transfer.EXTRA[action]
    raise ValueError("仅支持已添加网站的空白草稿字段教学")


def _validate(body):
    action = body.get("action")
    if action in web_draft_discrepancies.ACTIONS:
        return web_draft_discrepancies.validate(body)
    if action in ("history", "review_fill"):
        return web_draft_history.validate(body)
    if action in LIBRARY.actions:
        return LIBRARY.validate(body)
    keys = _keys(action)
    if (action == "compare" or action in web_draft_transfer.EXTRA) and body.get("include_training") is True:
        keys = keys | {"include_training"}
    if action != "entries" and "field_limits" in body:
        keys = keys | {"field_limits"}
    if set(body) != keys or not web_lessons.valid_binding(body):
        raise ValueError("仅支持已添加网站的空白草稿字段教学")
    if action == "entries":
        return
    _validate_rule(body)


def _validate_rule(body):
    rule = body["rule"]
    if (not isinstance(rule, dict) or not _route(rule)
            or rule["title"] not in ("title", "headline", "semantic")
            or rule["body"] not in ("body", "content", "plaintext", "semantic") or rule["order"] not in ("title-first", "body-first")):
        raise ValueError("不支持此草稿版式")
    if "field_limits" in body:
        web_draft_transfer.check_limits(rule, body["field_limits"])
        if "limits" in body and body["limits"] != body["field_limits"]:
            raise ValueError(STALE)


def _review(body, stamp, state, issued):
    from .web_automation import digest
    fields = {key: body[key] for key in FIELDS - {"action"}}
    if "field_limits" in body:
        fields["field_limits"] = body["field_limits"]
    return digest([stamp, state, issued, fields])


def _verified(result, body):
    # A teaching page is not an independent observation. A missing or inconsistent
    # limit stays unknown, including when a pre-upgrade client verified one sample.
    limits = body.get("field_limits", {})
    if result["passes"] == 1:
        result["first_limits"] = limits
    else:
        first = result.pop("first_limits", {})
        result["limits"] = {k: limits[k] if k in limits and first.get(k) == limits[k] else -1
                            for k in ("title", "body")}


def _progress(state):
    if "rule" not in state:
        return {"state": None}
    # All candidate links stay in the guest and its local panel. Return only
    # enough of the active rule for a local comparison, never an approval.
    route = {k: v for k, v in state["rule"].items() if k in ("path", "path_digest", "intent")}
    return {"state": {"route": route, "passes": state["passes"], "version": state["version"],
                      "blocked": bool(state.get("blocked"))}}


def _save(db, key, state):
    # A deletion must also invalidate outstanding confirmations for an empty slot.
    state["revision"] = uuid4().hex
    db.execute("INSERT OR REPLACE INTO directory.web_draft_lessons VALUES (?,?,?,?,?)",
               (*key, json.dumps(state)))


def _manage(db, key, body, stamp, state, now):
    states = {"draft": state} if "rule" in state else {}
    if body["action"] != "library":
        state = LIBRARY.change(body, stamp, states, now)
        _save(db, key, state)
        states = {"draft": state} if "rule" in state else {}
    return LIBRARY.catalog(body, stamp, states, now)


def handle(store, body):
    from . import web_draft_public

    if body.get("action") in web_draft_public.ACTIONS:
        return web_draft_public.handle(store, body)
    _validate(body)
    with store.connection() as db:
        readonly = body["action"] in ("entries", "locate", "library", "history", "lookup", "discrepancies")
        db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
        key, account, policy, stamp = web_lessons.scope_for(store, db, body, "fields")
        if body["action"] in web_draft_discrepancies.ACTIONS:
            return web_draft_discrepancies.handle(db, key, body, stamp)
        if body["action"] in ("history", "review_fill"):
            return web_draft_history.read(db, key, body, stamp)
        row = db.execute("SELECT data FROM directory.web_draft_lessons WHERE " + web_lessons.KEY, key).fetchone()
        state = json.loads(row[0]) if row else {}
        if body["action"] == "entries":
            return _progress(state)
        now = int(time.time())
        if body["action"] in LIBRARY.actions:
            return _manage(db, key, body, stamp, state, now)
        if body["action"] != "inspect":
            issued = body["issued"]
            if (type(issued) is not int or not 0 <= now - issued < 90
                    or body["review"] != _review(body, stamp, state, issued)):
                raise ValueError(STALE)
        if body["action"] == "locate":
            # Keep the original deadline. No new review, sample, preview or transfer.
            return {"expires": min(now + 5, body["issued"] + 90)}
        if body["action"] in ("compare", "lookup") or body["action"] in web_draft_transfer.EXTRA:
            from .manual_platforms import learning_origin
            if not web_lessons.matches(state, body["rule"]):
                raise ValueError("请先在当前页面核对并验证草稿字段")
            target = (learning_origin(db, body["site"], key[1]), body["principal"])
            if body["action"] == "lookup":
                return dict(web_draft_lookup.page(db, key[0], target, body), review=body["review"], issued=body["issued"])
            if body["action"] != "compare":
                return web_draft_transfer.handle(store, db, body, target, account, policy)
        elif body["action"] != "inspect":
            state = web_lessons.change(state, body, verified=_verified)
            _save(db, key, state)
        view = {k: state[k] for k in ("version", "rule", "passes", "blocked", "previous") if k in state}
        result = {"state": view or None, "review": _review(body, stamp, state, now), "issued": now,
                  "can_compare": web_lessons.matches(state, body["rule"]), "seen": body["sample"] in state.get("samples", [])}
        if body["action"] == "compare":
            trained = web_draft_transfer.training_options(store, db, body, policy, target)
            result["drafts"] = web_draft_transfer.summaries(db, target, topic=key[0], trained=trained)
        return result

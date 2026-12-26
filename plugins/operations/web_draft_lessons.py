"""Validate the held page and scope for field lessons and separately confirmed transfers."""
import json
import re
import time
from uuid import uuid4

from . import web_draft_checks, web_draft_transfer

SCHEMA = web_draft_transfer.SCHEMA + web_draft_checks.SCHEMA + """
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
FIELDS = {"worker", "site", "principal", "version", "generation", "rule", "sample", "local", "action"}
STALE = "页面、账号或草稿步骤已变化，请重新识别"
KEY = "topic=? AND account=? AND site=? AND principal=?"


def _route(rule):
    base = {"path", "title", "body", "order"}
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
    if action in ("adopt", "verify", "forget", "restore", "compare"):
        return FIELDS | {"review", "issued"}
    if isinstance(action, str) and action in web_draft_transfer.EXTRA:
        return FIELDS | {"review", "issued"} | web_draft_transfer.EXTRA[action]
    raise ValueError("仅支持已添加网站的空白草稿字段教学")


def _validate(body):
    action = body.get("action")
    keys = _keys(action)
    if (action == "compare" or action in web_draft_transfer.EXTRA) and body.get("include_training") is True:
        keys = keys | {"include_training"}
    if action != "entries" and "field_limits" in body:
        keys = keys | {"field_limits"}
    if (set(body) != keys
            or body["local"] is not True or type(body["generation"]) is not int or type(body["version"]) is not int
            or not isinstance(body["worker"], str) or not body["worker"]
            or not isinstance(body["site"], str) or not re.fullmatch(r"manual-[a-f0-9]{32}", body["site"])
            or any(not isinstance(body[k], str) or not re.fullmatch("[a-f0-9]{64}", body[k])
                   for k in ("principal", "sample"))):
        raise ValueError("仅支持已添加网站的空白草稿字段教学")
    if action == "entries":
        return
    _validate_rule(body)


def _validate_rule(body):
    rule = body["rule"]
    if (not isinstance(rule, dict) or not _route(rule)
            or rule["title"] not in ("title", "headline")
            or rule["body"] not in ("body", "content", "plaintext") or rule["order"] not in ("title-first", "body-first")):
        raise ValueError("不支持此草稿版式")
    if "field_limits" in body:
        web_draft_transfer.check_limits(rule, body["field_limits"])
        if "limits" in body and body["limits"] != body["field_limits"]:
            raise ValueError(STALE)


def _scope(store, db, body):
    from . import web_automation, web_control
    from .session_authority import revision
    from .worker_heartbeat import connected

    if not store.workspace or not connected(db, body["worker"]) or web_control.task_conflict(db):
        raise ValueError(STALE)
    policy = web_automation._authorize(store, db, {**body, "task": "fields"}, local=True)
    scope = store.scope
    key = (scope["id"], scope["account"], body["site"], body["principal"])
    login = web_draft_checks.recent_login(db, key[1], key[2], body["worker"])
    if not login or web_automation.digest(login["account_id"]) != body["principal"]:
        raise ValueError("请在本窗口检查登录并核对当前账号后再识别")
    account = login["account_id"]
    selection = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    return key, account, policy, [str(store.workspace.root), scope["business_id"], key, scope["run_epoch"],
                 revision(db, "binding", scope["business_id"]),
                 revision(db, "topic_review", scope["id"]), login["checked"], selection[0] if selection else None]


def _review(body, stamp, state, issued):
    from .web_automation import digest
    fields = {key: body[key] for key in FIELDS - {"action"}}
    if "field_limits" in body:
        fields["field_limits"] = body["field_limits"]
    return digest([stamp, state, issued, fields])


def _replace(state, rule, sample):
    previous = state.get("rule") if state.get("passes") == 2 else state.get("previous")
    result = dict(rule=rule, passes=0, version=state.get("version", 0) + 1, samples=[sample])
    if previous and previous != rule:
        result["previous"] = previous
    return result


def _change(state, body):
    action, rule, sample = body["action"], body["rule"], body["sample"]
    if action == "adopt":
        if "rule" in state and not state.get("blocked"):
            raise ValueError("已有字段规则，请先验证或确认变化并冻结")
        return _replace(state, rule, sample)
    if "rule" not in state:
        raise ValueError(STALE)
    if action == "forget":
        return {}
    if action == "restore" and state.get("previous"):
        return _replace(state, state["previous"], sample)
    if action != "verify" or state.get("blocked"):
        raise ValueError(STALE)
    if state["rule"] != rule:
        return {**state, "blocked": True}
    if sample in state["samples"] or state["passes"] >= 2:
        raise ValueError("请另开一份空白草稿验证，同一页面不能重复计数")
    return _verified(state, sample, body.get("field_limits", {}))


def _verified(state, sample, limits):
    # A teaching page is not an independent observation. A missing or inconsistent
    # limit stays unknown, including when a pre-upgrade client verified one sample.
    result = {**state, "passes": state["passes"] + 1, "samples": [*state["samples"], sample]}
    if not state["passes"]:
        result["first_limits"] = limits
    else:
        first = result.pop("first_limits", {})
        result["limits"] = {k: limits[k] if k in limits and first.get(k) == limits[k] else -1
                            for k in ("title", "body")}
    return result


def _matches(state, rule):
    return state.get("passes") == 2 and not state.get("blocked") and state["rule"] == rule


def _progress(state):
    if "rule" not in state:
        return {"state": None}
    # All candidate links stay in the guest and its local panel. Return only
    # enough of the active rule for a local comparison, never an approval.
    route = {k: v for k, v in state["rule"].items() if k in ("path", "path_digest", "intent")}
    return {"state": {"route": route, "passes": state["passes"], "version": state["version"],
                      "blocked": bool(state.get("blocked"))}}


def handle(store, body):
    _validate(body)
    with store.connection() as db:
        db.execute("BEGIN" if body["action"] == "entries" else "BEGIN IMMEDIATE")
        key, account, policy, stamp = _scope(store, db, body)
        row = db.execute("SELECT data FROM directory.web_draft_lessons WHERE " + KEY, key).fetchone()
        state = json.loads(row[0]) if row else {}
        if body["action"] == "entries":
            return _progress(state)
        now = int(time.time())
        if body["action"] != "inspect":
            issued = body["issued"]
            if (type(issued) is not int or not 0 <= now - issued < 90
                    or body["review"] != _review(body, stamp, state, issued)):
                raise ValueError(STALE)
        if body["action"] == "compare" or body["action"] in web_draft_transfer.EXTRA:
            from .manual_platforms import learning_origin
            if not _matches(state, body["rule"]):
                raise ValueError("请先在当前页面核对并验证草稿字段")
            target = (learning_origin(db, body["site"], key[1]), body["principal"])
            if body["action"] != "compare":
                return web_draft_transfer.handle(store, db, body, target, account, policy)
        elif body["action"] != "inspect":
            state = _change(state, body)
            # A deletion must also invalidate outstanding confirmations for an empty slot.
            state["revision"] = uuid4().hex
            db.execute("INSERT OR REPLACE INTO directory.web_draft_lessons VALUES (?,?,?,?,?)",
                       (*key, json.dumps(state)))
        view = {k: state[k] for k in ("version", "rule", "passes", "blocked", "previous") if k in state}
        result = {"state": view or None, "review": _review(body, stamp, state, now), "issued": now,
                  "can_compare": _matches(state, body["rule"]), "seen": body["sample"] in state.get("samples", [])}
        if body["action"] == "compare":
            trained = web_draft_transfer.training_options(store, db, body, policy, target)
            result["drafts"] = web_draft_transfer.summaries(db, target, topic=key[0], trained=trained)
        return result

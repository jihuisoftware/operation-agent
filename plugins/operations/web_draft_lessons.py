"""Learn how to identify two empty draft fields. No field values, scripts or write grants."""
import json
import re
import time
from uuid import uuid4

SCHEMA = """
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


def _validate(body):
    action = body.get("action")
    if (action not in ("inspect", "adopt", "verify", "forget", "restore", "compare")
            or set(body) != (FIELDS if action == "inspect" else FIELDS | {"review", "issued"})
            or body["local"] is not True or type(body["generation"]) is not int or type(body["version"]) is not int
            or not isinstance(body["worker"], str) or not body["worker"]
            or not isinstance(body["site"], str) or not re.fullmatch(r"manual-[a-f0-9]{32}", body["site"])
            or any(not isinstance(body[k], str) or not re.fullmatch("[a-f0-9]{64}", body[k])
                   for k in ("principal", "sample"))):
        raise ValueError("仅支持已添加网站的空白草稿字段教学")
    rule = body["rule"]
    if (not isinstance(rule, dict) or set(rule) != {"path", "title", "body", "order"}
            or rule["path"] not in PATHS or rule["title"] not in ("title", "headline")
            or rule["body"] not in ("body", "content") or rule["order"] not in ("title-first", "body-first")):
        raise ValueError("不支持此草稿版式")


def _scope(store, db, body):
    from . import web_automation, web_control
    from .session_authority import revision
    from .worker_heartbeat import connected

    if not store.workspace or not connected(db, body["worker"]) or web_control.task_conflict(db):
        raise ValueError(STALE)
    web_automation._authorize(store, db, {**body, "task": "fields"}, local=True)
    scope = store.scope
    key = (scope["id"], scope["account"], body["site"], body["principal"])
    row = db.execute("SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?", key[1:3]).fetchone()
    login = json.loads(row[0]) if row else {}
    account = login.get("account_id", "")
    if (login.get("state") != "logged_in" or not account or account.startswith("web-")
            or login.get("worker") != body["worker"] or web_automation.digest(account) != body["principal"]
            or not 0 <= time.time() - login["checked"] < 900):
        raise ValueError("请在本窗口检查登录并核对当前账号后再识别")
    selection = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    return key, [str(store.workspace.root), scope["business_id"], key, scope["run_epoch"],
                 revision(db, "binding", scope["business_id"]),
                 revision(db, "topic_review", scope["id"]), login["checked"], selection[0] if selection else None]


def _review(body, stamp, state, issued):
    from .web_automation import digest
    return digest([stamp, state, issued, {key: body[key] for key in FIELDS - {"action"}}])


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
    return {**state, "passes": state["passes"] + 1, "samples": [*state["samples"], sample]}


def _draft_lengths(db):
    from .content_library import JOIN, FILTERS
    from .lesson_privacy import sensitive

    rows = db.execute("SELECT c.data " + JOIN + " AND " + FILTERS["drafts"] + " ORDER BY c.rowid DESC LIMIT 10")
    results = []
    for row in rows:
        draft = json.loads(row[0])
        title, text = draft.get("title"), draft.get("body")
        if (draft.get("debug_id") or draft.get("visibility", "public") != "public"
                or not isinstance(title, str) or not title.strip() or not title.isprintable() or len(title) > 200
                or not isinstance(text, str) or not text.strip() or len(text) > 24576):
            continue
        # A native textarea normalizes CRLF and CR to LF. HTML maxlength counts UTF-16 units.
        normalized = text.replace("\r\n", "\n")
        if sensitive(title + "\n" + normalized):
            continue
        results.append({"title": title, "title_units": len(title.encode("utf-16-le")) // 2,
                        "body_units": len(normalized.encode("utf-16-le")) // 2})
    return results


def _matches(state, rule):
    return state.get("passes") == 2 and not state.get("blocked") and state["rule"] == rule


def handle(store, body):
    _validate(body)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        key, stamp = _scope(store, db, body)
        row = db.execute("SELECT data FROM directory.web_draft_lessons WHERE " + KEY, key).fetchone()
        state = json.loads(row[0]) if row else {}
        now = int(time.time())
        if body["action"] != "inspect":
            issued = body["issued"]
            if (type(issued) is not int or not 0 <= now - issued < 90
                    or body["review"] != _review(body, stamp, state, issued)):
                raise ValueError(STALE)
        if body["action"] not in ("inspect", "compare"):
            state = _change(state, body)
            # A deletion must also invalidate outstanding confirmations for an empty slot.
            state["revision"] = uuid4().hex
            db.execute("INSERT OR REPLACE INTO directory.web_draft_lessons VALUES (?,?,?,?,?)",
                       (*key, json.dumps(state)))
        view = {k: state[k] for k in ("version", "rule", "passes", "blocked", "previous") if k in state}
        result = {"state": view or None, "review": _review(body, stamp, state, now), "issued": now,
                  "can_compare": _matches(state, body["rule"]), "seen": body["sample"] in state.get("samples", [])}
        if body["action"] == "compare":
            if not result["can_compare"]:
                raise ValueError("请先在当前页面核对并验证草稿字段")
            result["drafts"] = _draft_lengths(db)
        return result

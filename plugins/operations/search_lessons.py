"""Foreground, one-page public searches on a user-chosen web shortcut."""
import hashlib
import json
import re
import time
import uuid
from urllib.parse import urlsplit

from . import search_lesson_versions as versions
from .business_run import active
from .policy import now_iso
from .execution.endpoints import current_window
from .execution.search import SearchRequest
from .execution_pause import ExecutionPaused
from .workspace_execution import claim_account, release_account

SCHEMA = """
CREATE TABLE IF NOT EXISTS search_lessons(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    account TEXT NOT NULL, site TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(topic, account, site));
CREATE TRIGGER IF NOT EXISTS lesson_remove AFTER DELETE ON search_lessons BEGIN
    DELETE FROM account_leases WHERE account_id=OLD.account AND topic_id=OLD.topic
        AND command_id=json_extract(OLD.data,'$.pending.id'); END;
""" + versions.SCHEMA
_FIELDS = {
    "status": set(), "save": {"revision", "rule"}, "disable": {"revision"},
    "begin": {"revision", "mode", "keyword"}, "finish": {"revision", "attempt", "ids"},
    "cancel": {"revision", "attempt"}, "drift": {"revision", "attempt", "reason"},
    "probe": {"revision", "entry", "keyword"}, "suggest": {"revision", "attempt", "rule", "count"},
    "history": set(), "replace": {"revision", "rule"}, "restore": {"revision", "version"},
}
_CONTEXT = {"action", "site", "account", "worker", "epoch"}


def _origin(db, site, account):
    row = db.execute("SELECT data FROM directory.preferences WHERE id=?", ("manual-platforms:" + account,)).fetchone()
    page = next((item for item in json.loads(row[0]) if item["id"] == site), None) if row else None
    if not page:
        raise ValueError("手动平台已移除或账号不匹配")
    parsed = urlsplit(page["url"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("学习搜索仅支持 HTTPS 网站")
    return "https://" + parsed.hostname + (f":{parsed.port}" if parsed.port not in (None, 443) else "")


def _selected(store, db):
    scope = store.scope
    topic = db.execute(
        """SELECT t.id FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id
           WHERE b.id=? AND b.account=? AND t.archived=0
           ORDER BY t.id=(SELECT json_extract(data,'$.topic_id') FROM directory.preferences WHERE id='selection')
           DESC, t.rowid LIMIT 1""", (scope["business_id"], scope["account"])
    ).fetchone()
    return topic and topic[0] == scope["id"]


def _binding(store, db, body):
    scope = store.scope
    if (type(body["epoch"]) is not int or body["epoch"] != scope["run_epoch"]
            or body["account"] != scope["account"] or (body["action"] != "cancel" and not _selected(store, db))):
        raise ValueError("业务、主题或账号已变化，请重新选择")
    if body["action"] in ("disable", "cancel"):
        return None
    if not active(store, db):
        raise ValueError("当前业务已切换或暂停")
    return current_window(store, db, body["worker"])


def _digest(salt, value):
    return hashlib.sha256((salt + value).encode()).hexdigest()


def _input(body, lesson):
    keyword = SearchRequest(body["keyword"], 5).keyword
    if not re.fullmatch(r"[a-zA-Z0-9一-鿿 ]{1,40}", keyword):
        raise ValueError("请使用不超过 40 字的普通中英文关键词")
    if body["action"] == "probe":
        if lesson.get("rule") or lesson.get("suspended"):
            raise ValueError("已有规则，请通过重新示范修改")
        # Discovery only checks the chosen route. Its keyword never enters the trial ledger.
        return {"entry": versions.validate_entry(body["entry"])}
    mode = "search" if lesson["passes"] == 2 else "trial"
    if not lesson.get("rule") or body["mode"] != mode:
        raise ValueError("请先确认示范并按顺序完成两次试跑")
    versions.validate_rule(lesson["rule"])
    word = _digest(lesson["salt"], keyword.casefold())
    if word == lesson.get("word"):
        raise ValueError("请换一个关键词完成第二次试跑")
    return {"word": word}


def _begin(store, db, body, lesson, window):
    binding = _input(body, lesson)
    attempt = "lesson-" + uuid.uuid4().hex
    command = {"id": attempt, "kind": "search_lesson", "expires": time.time() + 30}
    try:
        claimed = claim_account(store, db, command, body["worker"])
    except ExecutionPaused as exc:
        raise ValueError(str(exc)) from exc
    if not claimed:
        raise ValueError("该账号正在执行其他任务，请稍后再试")
    lesson["pending"] = {"id": attempt, "window": window, **binding}
    return {"attempt": attempt, **(binding if "entry" in binding else {})}


def _finish(store, db, body, lesson, window):
    pending = lesson.get("pending")
    if not pending or pending["id"] != body["attempt"]:
        raise ValueError("本次搜索已结束或已停用")
    owner = db.execute("""SELECT expires FROM directory.account_leases WHERE account_id=?
                       AND topic_id=? AND worker=? AND command_id=?""",
                       (body["account"], store.scope["id"], body["worker"], pending["id"])).fetchone()
    if not owner:
        raise ValueError("搜索已由其他窗口接管")
    if body["action"] != "cancel":
        if ("entry" in pending) != (body["action"] == "suggest"):
            raise ValueError("搜索回执与本次操作不匹配")
        if owner[0] <= time.time() or pending["window"] != window:
            raise ValueError("搜索窗口已变化，请重新试跑")
        if body["action"] == "drift":
            versions.suspend(lesson, body["reason"])
        elif body["action"] == "suggest":
            _check_suggestion(body, pending["entry"])
        else:
            _record(lesson, body["ids"], pending)
    release_account(store, db, pending["id"], body["worker"])
    del lesson["pending"]


def _check_suggestion(body, entry):
    rule = versions.validate_rule(body["rule"])
    if (any(rule[key] != value for key, value in entry.items())
            or type(body["count"]) is not int or not 1 <= body["count"] <= 5):
        raise ValueError("结果未匹配已确认的搜索入口，未生成候选步骤")


def _record(lesson, ids, pending):
    if (not isinstance(ids, list) or len(ids) > 5
            or any(not isinstance(item, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", item) for item in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("结果标识无效")
    if lesson["passes"] == 2:
        return
    signature = _digest(lesson["salt"], json.dumps(sorted(ids)))
    if not ids or signature == lesson.get("results"):
        raise ValueError("试跑需要非空且有变化的结果，请检查页面或更换关键词")
    lesson["passes"] += 1
    if lesson["passes"] == 1:
        lesson.update(word=pending["word"], results=signature)
    else:
        del lesson["word"], lesson["results"]
        lesson["verified_at"] = now_iso()


def _change(store, db, body, lesson, window, key):
    action = body["action"]
    if action == "disable":
        if lesson.get("pending"):
            db.execute("DELETE FROM directory.account_leases WHERE topic_id=? AND command_id=?",
                       (store.scope["id"], lesson["pending"]["id"]))
        versions.forget(db, key)
        lesson.clear()
        lesson["passes"] = 0
        return True
    if action == "save":
        if lesson.get("rule") or lesson.get("suspended"):
            raise ValueError("已有规则，请在重新示范后确认修改")
        versions.require_idle(db, key, lesson)
        lesson.update(rule=versions.validate_rule(body["rule"]), salt=uuid.uuid4().hex, version=1)
        return True
    if action in ("replace", "restore"):
        versions.revise(db, key, body, lesson)
        return True
    previous = lesson["passes"]
    _finish(store, db, body, lesson, window)
    return action == "drift" or lesson["passes"] != previous


def _action(body):
    action = body.get("action")
    if (not isinstance(action, str) or action not in _FIELDS or body.keys() != _CONTEXT | _FIELDS[action]
            or not all(isinstance(body[k], str) and 0 < len(body[k]) <= 128 for k in ("account", "worker", "site"))):
        raise ValueError("搜索教学参数不完整或包含额外指令")
    return action


def request(store, body):
    action = _action(body)
    key = (store.scope["id"], body["account"], body["site"])
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        window = _binding(store, db, body)
        origin = _origin(db, body["site"], body["account"])
        row = db.execute("SELECT revision,data FROM directory.search_lessons WHERE topic=? AND account=? AND site=?",
                         key).fetchone()
        revision, lesson = (row[0], json.loads(row[1])) if row else (0, {"passes": 0})
        response = {"origin": origin}
        if action == "history":
            response["history"] = versions.history(db, key)
        elif action != "status":
            if type(body["revision"]) is not int or body["revision"] != revision:
                raise ValueError("搜索规则已变化，请重新打开学习搜索")
            if action in ("begin", "probe"):
                response.update(_begin(store, db, body, lesson, window))
            elif _change(store, db, body, lesson, window, key):
                revision += 1
            if action == "suggest":
                response["suggestion"] = {"rule": body["rule"], "count": body["count"]}
            db.execute("""INSERT INTO directory.search_lessons VALUES (?,?,?,?,?)
                          ON CONFLICT(topic,account,site) DO UPDATE SET revision=excluded.revision,data=excluded.data""",
                       (*key, revision, json.dumps(lesson)))
        return {**response, **versions.public(lesson), "revision": revision}


def catalog(store):
    """Directory reads do not need a running webview or access to browser cookies."""
    with store.connection() as db:
        db.execute("BEGIN")
        if not active(store, db) or not _selected(store, db):
            raise ValueError("请切换到正在运行的业务与当前主题")
        account = store.scope["account"]
        rows = db.execute("""SELECT site,data FROM directory.search_lessons
            WHERE topic=? AND account=? ORDER BY site""", (store.scope["id"], account))
        return {"items": [item for row in rows if (item := versions.catalog_item(*row))]}

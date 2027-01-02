"""Foreground, one-page public searches on a user-chosen web shortcut."""
import hashlib
import json
import re
import time
import unicodedata
import uuid

from . import search_lesson_quality as quality
from . import article_lessons, article_navigation, article_versions, search_materials, search_reading, search_schedule, search_series
from . import search_lesson_access as access
from . import search_lesson_versions as versions
from .business_run import active
from .lesson_privacy import sensitive
from .manual_platforms import learning_origin, selected_topic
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
""" + versions.SCHEMA + article_versions.SCHEMA
_FIELDS = {
    **search_schedule.FIELDS,
    **article_lessons.FIELDS,
    "status": set(), "save": {"revision", "rule"}, "disable": {"revision"},
    "begin": {"revision", "mode", "keyword", "guard_version"}, "finish": {"revision", "attempt", "ids"},
    "gate": {"revision", "attempt", "phase"},
    "cancel": {"revision", "attempt"}, "drift": {"revision", "attempt", "reason"},
    "probe": {"revision", "entry", "keyword", "guard_version"}, "suggest": {"revision", "attempt", "rule", "count"},
    "history": set(), "replace": {"revision", "rule"}, "restore": {"revision", "version"},
}
_CONTEXT = {"action", "site", "account", "worker", "epoch"}


def _binding(store, db, body):
    scope = store.scope
    if (type(body["epoch"]) is not int or body["epoch"] != scope["run_epoch"]
            or body["account"] != scope["account"] or (body["action"] != "cancel" and not selected_topic(store, db))):
        raise ValueError("业务、主题或账号已变化，请重新选择")
    if body["action"] in ("disable", "cancel"):
        return None
    if not active(store, db):
        raise ValueError("当前业务已切换或暂停")
    return current_window(store, db, body["worker"])


def _digest(salt, value):
    return hashlib.sha256((salt + value).encode()).hexdigest()


def _discovery(body, lesson):
    # A repair borrows only the foreground discovery path. The old rule stays
    # suspended, with no trial salt, scheduled access or credit for this visit.
    binding = {"entry": versions.validate_entry(body["entry"])}
    if lesson.get("rule"):
        raise ValueError("已有规则，请通过重新示范修改")
    if lesson.get("suspended") or "repair_version" in body:
        version = body.get("repair_version")
        if (not lesson.get("suspended") or lesson.get("blocked") not in versions.REASONS
                or type(version) is not int or version != lesson.get("version", 1)):
            raise ValueError("原规则或暂停状态已变化，请重新确认探索入口")
        binding["repair_version"] = version
    return binding


def _input(body, lesson):
    keyword = unicodedata.normalize("NFC", SearchRequest(body["keyword"], 5).keyword)
    if sensitive(keyword, keyword=True):
        raise ValueError("关键词可能含敏感信息，请换一个公开词语")
    if not re.fullmatch(r"[a-zA-Z0-9À-ÖØ-öø-ſ一-鿿ぁ-ゖァ-ヺー가-힣 ]{1,40}", keyword):
        raise ValueError("请使用不超过 40 字的公开关键词，仅含中日韩文字、常用拉丁字母、数字或空格")
    if body["action"] == "probe":
        return _discovery(body, lesson)
    mode = "search" if lesson["passes"] == 2 else "trial"
    if not lesson.get("rule") or body["mode"] != mode:
        raise ValueError("请先确认示范并按顺序完成两次试跑")
    versions.validate_rule(lesson["rule"])
    word = _digest(lesson["salt"], keyword.casefold())
    if word == lesson.get("word"):
        raise ValueError("请换一个关键词完成第二次试跑")
    return {"word": word, "mode": mode}


def _begin(store, db, body, lesson, window):
    if type(body.get("guard_version")) is not int or body["guard_version"] != 1:
        raise ValueError("请更新桌面端后再使用单次搜索许可")
    binding = _input(body, lesson)
    if body["action"] in ("schedule_begin", "schedule_next"):
        search_schedule.consume(store, db, body, lesson)
        binding["scheduled"] = lesson["booking"]["id"]
        binding["series"] = body["action"] == "schedule_next"
    else:
        search_schedule.stop_waiting(lesson)
        search_reading.clear(lesson)
    attempt = "lesson-" + uuid.uuid4().hex
    command = {"id": attempt, "kind": "search_lesson", "expires": time.time() + 30}
    try:
        claimed = claim_account(store, db, command, body["worker"])
    except ExecutionPaused as exc:
        raise ValueError(str(exc)) from exc
    if not claimed:
        raise ValueError("该账号正在执行其他任务，请稍后再试")
    # A successful claim proves the preceding lease is no longer live.
    quality.complete(lesson, "unknown")
    lesson.pop("recent", None)
    lesson.pop("rejected_cleanup", None)
    lesson["pending"] = {"id": attempt, "window": window, "session": body["session"],
                         "next": "navigate", "wait_for_results": True, **binding}
    article_lessons.bind_search(store, db, lesson)
    return {"attempt": attempt, "guard_version": 1, "wait_for_results": True,
            **(binding if "entry" in binding else {"track_stop": True})}


def _cleanup_key(lesson, body):
    # A rejected trial used to retain its lease until the renderer cancelled it.
    # Accept that cleanup without retaining a usable attempt or worker identifier.
    return _digest(lesson["salt"], json.dumps([body["worker"], body["attempt"]]))


def _finish(store, db, body, lesson, window) -> str | None:
    pending = lesson.get("pending")
    if not pending and body["action"] == "cancel":
        if search_series.lost_receipt(lesson, body):
            search_schedule.stop_waiting(lesson)
            return None
        if lesson.get("rejected_cleanup") and lesson["rejected_cleanup"] == _cleanup_key(lesson, body):
            del lesson["rejected_cleanup"]
            return None
    if not pending or access.client_attempt(pending) != body["attempt"]:
        raise ValueError("本次搜索已结束或已停用")
    if pending.get("detail") and body["action"] != "cancel":
        raise ValueError("正文许可不能用于搜索")
    owner = db.execute("""SELECT expires FROM directory.account_leases WHERE account_id=?
                       AND topic_id=? AND worker=? AND command_id=?""",
                       (body["account"], store.scope["id"], body["worker"], pending["id"])).fetchone()
    if not owner:
        raise ValueError("搜索已由其他窗口接管")
    if body["action"] == "cancel":
        live = quality.owns(quality.live_lease(store, db), store.scope["id"], pending)
        outcome = body.get("reason", "unknown") if live else "unknown"
    else:
        if owner[0] <= time.time() or pending["window"] != window:
            raise ValueError("搜索窗口已变化，请重新试跑")
        outcome = _outcome(body, lesson, pending)
        if outcome == "success" and pending.get("mode") == "search":
            article_lessons.remember(store, db, lesson, pending, body["ids"])
            if pending.get("scheduled"):
                lesson["booking"]["count"] = len(body["ids"])
    release_account(store, db, pending["id"], body["worker"])
    quality.complete(lesson, outcome, empty=outcome == "success" and body.get("ids") == [])
    if outcome in quality.TRIAL_ISSUES:
        lesson["rejected_cleanup"] = _cleanup_key(lesson, body)
        return quality.TRIAL_ISSUES[outcome]
    return None


def _outcome(body, lesson, pending):
    if ("entry" in pending) != (body["action"] == "suggest"):
        raise ValueError("搜索回执与本次操作不匹配")
    if body["action"] == "drift":
        versions.suspend(lesson, body["reason"])
        return "failed"
    if pending.get("next") != "finish":
        raise ValueError(access.STALE)
    if body["action"] == "suggest":
        _check_suggestion(body, pending["entry"])
        return "success"
    return _record(lesson, body["ids"], pending)


def _check_suggestion(body, entry):
    rule = versions.validate_rule(body["rule"])
    if (any(rule[key] != value for key, value in entry.items())
            or type(body["count"]) is not int or not 1 <= body["count"] <= 5):
        raise ValueError("结果未匹配已确认的搜索入口，未生成候选步骤")


def _record(lesson, ids, pending):
    if (not isinstance(ids, list) or len(ids) > 5
            or any(not isinstance(item, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", item) for item in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("结果标识无效")
    if lesson["passes"] == 2:
        return "success"
    if not ids:
        return "no_results"
    signature = _digest(lesson["salt"], json.dumps(sorted(ids)))
    if signature == lesson.get("results"):
        return "same_results"
    lesson["passes"] += 1
    if lesson["passes"] == 1:
        lesson.update(word=pending["word"], results=signature)
    else:
        del lesson["word"], lesson["results"]
        lesson["verified_at"] = now_iso()
    return "success"


def _change(store, db, body, lesson, window, key):
    action = body["action"]
    if action == "disable":
        if lesson.get("pending"):
            db.execute("DELETE FROM directory.account_leases WHERE topic_id=? AND command_id=?",
                       (store.scope["id"], lesson["pending"]["id"]))
        versions.forget(db, key)
        lesson.clear()
        lesson["passes"] = 0
        return True, None
    if action == "save":
        if lesson.get("rule") or lesson.get("suspended"):
            raise ValueError("已有规则，请在重新示范后确认修改")
        versions.require_idle(db, key, lesson)
        lesson.update(rule=versions.validate_rule(body["rule"]), salt=uuid.uuid4().hex, version=1)
        return True, None
    if action in ("replace", "restore"):
        versions.revise(db, key, body, lesson)
        return True, None
    previous = lesson["passes"]
    rejected = _finish(store, db, body, lesson, window)
    return action == "drift" or lesson["passes"] != previous, rejected


def _extra_fields(action, body):
    extra = set()
    if isinstance(action, str) and action in search_schedule.CREATE and "request_id" in body:
        extra.add("request_id")
    if action == "probe" and "repair_version" in body:
        extra.add("repair_version")
    if isinstance(action, str) and (action in access.INTERACTIVE or action in article_lessons.FIELDS):
        if "session" not in body:
            raise ValueError("请更新桌面端并重新打开学习搜索")
        extra.add("session")
    if action == "cancel" and "reason" in body:
        if body["reason"] not in quality.STOP_REASONS:
            raise ValueError("未知的中断原因")
        extra.add("reason")
    if action == "finish" and "links" in body:
        extra.add("links")
    if action in ("article_begin", "article_byline_begin") and "guard_version" in body:
        if type(body["guard_version"]) is not int or body["guard_version"] != 1:
            raise ValueError("请更新正文教学后重新确认")
        extra.add("guard_version")
    return extra


def _action(body):
    action = body.get("action")
    extra = _extra_fields(action, body)
    if (not isinstance(action, str) or action not in _FIELDS or body.keys() != _CONTEXT | _FIELDS[action] | extra
            or not all(isinstance(body[k], str) and 0 < len(body[k]) <= 128 for k in ("account", "worker", "site"))):
        raise ValueError("搜索教学参数不完整或包含额外指令")
    return action


def _apply(store, db, body, lesson, window, key, origin, response):
    action = body["action"]
    if action in search_materials.FIELDS:
        response.update(search_materials.handle(store, db, body, lesson))
        return False, None
    if action in article_lessons.FIELDS:
        extra, changed = article_lessons.handle(store, db, lesson, body, window, response["session"], origin)
        response.update(extra)
        return changed, None
    if action in ("gate", "finish", "drift"):
        search_schedule.recheck(store, db, body, lesson)
    if action in ("begin", "probe", "schedule_begin", "schedule_next"):
        response.update(_begin(store, db, body, lesson, window))
    elif action in search_schedule.MANAGE:
        response.update(search_schedule.manage(store, db, body, lesson))
    elif action == "gate":
        response.update(access.gate(store, db, body, lesson, window))
    else:
        pending = lesson.get("pending", {})
        booking = lesson.get("booking") if pending.get("scheduled") else None
        changed, rejected = _change(store, db, body, lesson, window, key)
        if action == "finish" and "links" in body:
            response["article_choices"] = article_navigation.choices(store, db, lesson, body, origin, booking=booking)
        if action == "finish" and pending.get("series"):
            response.update(search_series.advance(lesson, body, search_schedule.now(), response.get("article_choices", [])))
        if action == "suggest":
            response["suggestion"] = {"rule": body["rule"], "count": body["count"]}
        return changed, rejected
    search_schedule.protect(lesson)
    return False, None


def request(store, body):
    action = _action(body)
    changed = False
    rejected = None
    key = (store.scope["id"], body["account"], body["site"])
    with store.connection() as db:
        db.execute("BEGIN" if action == "article_receipt" else "BEGIN IMMEDIATE")
        window = _binding(store, db, body)
        origin = learning_origin(db, body["site"], body["account"])
        row = db.execute("SELECT revision,data FROM directory.search_lessons WHERE topic=? AND account=? AND site=?",
                         key).fetchone()
        revision, lesson = (row[0], json.loads(row[1])) if row else (0, {"passes": 0})
        if lesson.get("paused") and action not in ("status", "history", "disable"):
            raise ValueError(access.PAUSED)
        response = {"origin": origin, **access.session(store, db, body, window, lesson)}
        if action == "history":
            response["history"] = versions.history(db, key)
        elif action != "status":
            if type(body["revision"]) is not int or body["revision"] != revision:
                raise ValueError("搜索规则已变化，请重新打开学习搜索")
            changed, rejected = _apply(store, db, body, lesson, window, key, origin, response)
            revision += int(changed)
            if changed:
                search_schedule.stop_waiting(lesson)
                search_reading.clear(lesson)
            if action not in ("article_history", "article_receipt") and action not in search_materials.FIELDS:
                db.execute("""INSERT INTO directory.search_lessons VALUES (?,?,?,?,?)
                              ON CONFLICT(topic,account,site) DO UPDATE SET revision=excluded.revision,data=excluded.data""",
                           (*key, revision, json.dumps(lesson)))
        if changed or action in search_schedule.MANAGE or action in ("status", "finish", "history", "article_list_clear"):
            response.update(search_schedule.timing(store, db, response.get("session"), lesson, revision))
        result = {**response, **versions.public(lesson), **article_lessons.view(lesson), "revision": revision}
    # A valid but unsuccessful trial is terminal. Commit the outcome and release
    # before reporting the negative result to the existing HTTP caller.
    if rejected:
        raise ValueError(rejected)
    return result


def catalog(store):
    """Directory reads do not need a running webview or access to browser cookies."""
    with store.connection() as db:
        db.execute("BEGIN")
        if not active(store, db) or not selected_topic(store, db):
            raise ValueError("请切换到正在运行的业务与当前主题")
        account = store.scope["account"]
        lease = quality.live_lease(store, db)
        rows = db.execute("""SELECT site,data,revision FROM directory.search_lessons
            WHERE topic=? AND account=? ORDER BY site""", (store.scope["id"], account))
        return {"epoch": store.scope["run_epoch"], "items": [item for row in rows if (
            item := versions.catalog_item(row["site"], row["data"], store.scope["id"], lease, row["revision"]))]}

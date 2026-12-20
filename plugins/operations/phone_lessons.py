"""Scoped mobile associations and bounded, offline demonstration records. No platform grants."""
import json
import re
import uuid

from . import phone_review
from .business_run import active
from .execution import lesson_board
from .manual_platforms import learning_origin, selected_topic
from .web_control import block_reason

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_lessons(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    account TEXT NOT NULL, site TEXT NOT NULL, device TEXT NOT NULL,
    revision INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(topic, account, site, device));
""" + lesson_board.SCHEMA

LAB = lesson_board.LAB
_BASE = {"action", "account", "site", "epoch", "device"}
_FIELDS = {
    **lesson_board.ACTIONS,
    "boardCancel": {"revision", "app"},
    "status": set(), "bind": {"revision", "app"}, "discard": {"revision"},
    **{key: {"revision", "app", "sample"} for key in ("sample", "begin", "finish")},
}
_PACKAGE = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
_DIGEST = r"[0-9a-f]{64}"


def _matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def _application(app):
    if not isinstance(app, dict) or set(app) != {"package", "version", "installer", "digest"}:
        raise ValueError("只接受应用身份字段")
    if (not _matches(_PACKAGE, app["package"]) or len(app["package"]) > 151
            or not _matches(r"[1-9][0-9]{0,18}", app["version"])
            or not _matches(_DIGEST, app["digest"])
            or not _matches(f"(?:null|{_PACKAGE})", app["installer"]) or len(app["installer"]) > 180):
        raise ValueError("无法确认应用身份")
    return app


def _sample(sample, phase):
    if (not isinstance(sample, dict) or set(sample) != {"nonce", "phase", "account", "query", "result", "draft"}
            or sample["phase"] != phase or sample["account"] not in ("alpha", "beta")
            or not _matches(r"q[012]", sample["query"])
            or not _matches("[a-f0-9-]{36}", sample["nonce"]) or str(uuid.UUID(sample["nonce"])) != sample["nonce"]):
        raise ValueError("教学场示范已失效或包含未知字段")
    index = sample["query"][1]
    expected = "none" if phase == "armed" else "item" + index
    if sample["result"] != expected:
        raise ValueError("搜索结果与示范素材不一致")
    if sample["draft"] == "none":
        return "search"
    for field in ("title", "summary"):
        if phase != "armed" and sample["draft"] == field + index:
            return field
    raise ValueError("草稿内容与示范素材不一致")


def _verify(body, lesson):
    if (lesson.get("app") != body["app"] or body["app"]["package"] != LAB
            or body["sample"]["account"] != lesson.get("login")):
        raise ValueError("应用身份、版本或演示账号已变化，停止学习")


def _next(body, lesson):
    action = body["action"]
    stage = lesson.get("stage", "none")
    if action == "discard":
        return {}
    if action == "bind" and stage == "none":
        app = _application(body["app"])
        if app["package"] != LAB:
            return {"stage": "linked", "app": app}
        first = body["sample"]
        mode = _sample(first, "sample")
        return {"stage": "one", "app": app, "login": first["account"], "mode": mode,
                "queries": [first["query"]], "first": first["nonce"]}
    if action == "bind" or stage not in ("one", "candidate", "pending"):
        raise ValueError("教学状态已变化，请刷新后再操作")
    sample = body["sample"]
    mode = _sample(sample, {"sample": "sample", "begin": "armed", "finish": "receipt"}[action])
    _verify(body, lesson)
    if action == "sample" and stage == "one":
        if sample["query"] in lesson["queries"] or sample["nonce"] == lesson["first"] or mode != lesson["mode"]:
            raise ValueError("请换一组素材，按相同的步骤再示范一次")
        lesson.pop("first")
        return {**lesson, "stage": "candidate", "queries": [*lesson["queries"], sample["query"]]}
    if action == "begin" and stage == "candidate" and sample["query"] not in lesson["queries"]:
        return {**lesson, "stage": "pending", "attempt": sample["nonce"], "test": sample["query"]}
    if action == "finish" and stage == "pending" and sample["nonce"] == lesson["attempt"]:
        verified = sample["query"] == lesson["test"] and mode == lesson["mode"]
        lesson.pop("attempt")
        return {**lesson, "stage": "verified" if verified else "drift"}
    raise ValueError("需要第三组素材或原试跑回执，不能重复执行")


def _check_scope(store, db, body):
    scope = store.scope
    if (type(body.get("epoch")) is not int or body["epoch"] != scope["run_epoch"]
            or body.get("account") != scope["account"] or not active(store, db) or not selected_topic(store, db)):
        raise ValueError("业务、主题或账号已变化，请重新选择")


def _recoveries(store, db, body):
    """Only project pending items for matching per-site aliases. Never return a replay token."""
    devices = body.get("devices")
    if (set(body) != {"action", "account", "epoch", "devices"} or not isinstance(devices, dict)
            or len(devices) > 128 or any(not _matches("manual-[a-f0-9]{32}", site)
                                       or not _matches(_DIGEST, device) for site, device in devices.items())):
        raise ValueError("请选择原手机和已添加的平台")
    rows = db.execute("""
        SELECT l.site,l.data
        FROM json_each(?) AS device
        JOIN directory.phone_lessons l ON l.topic=? AND l.account=?
          AND l.site=device.key AND l.device=device.value
        LEFT JOIN directory.lesson_board b ON b.topic=l.topic AND b.account=l.account
          AND b.site=l.site AND b.device=l.device AND b.login=json_extract(l.data,'$.login')
          AND b.card=json_extract(l.data,'$.test') AND b.surface='phone' AND b.saved IS NULL
        WHERE json_extract(l.data,'$.stage')='pending'
           OR (json_extract(l.data,'$.stage')='verified' AND b.attempt IS NOT NULL
               AND json_extract(l.data,'$.app.version')='2' AND json_extract(l.data,'$.mode') IN ('title','summary'))
        ORDER BY l.site""", (json.dumps(devices), store.scope["id"], body["account"]))
    pending = []
    for row in rows:
        lesson = json.loads(row["data"])
        if lesson["app"]["package"] != LAB:
            continue
        learning_origin(db, row["site"], body["account"])
        stage = "trial" if lesson["stage"] == "pending" else "card"
        key = store.scope["id"], body["account"], row["site"], devices[row["site"]]
        if stage == "card" and lesson_board.unissued(db, key, lesson):
            stage = "reservation"
        pending.append({"site": row["site"], "kind": stage, "card": lesson["test"], "login": lesson["login"]})
    return {"pending": pending}


def _validate(db, body):
    action = body.get("action")
    if not isinstance(action, str) or action not in _FIELDS:
        raise ValueError("未知教学操作")
    fields = _BASE | _FIELDS[action]
    if action != "status":
        fields.add("review")
    if action == "bind" and _application(body.get("app"))["package"] == LAB:
        fields.add("sample")
    if (set(body) != fields or not _matches(_DIGEST, body.get("device"))
            or not _matches("manual-[a-f0-9]{32}", body.get("site"))):
        raise ValueError("只接受已选手机和平台的教学字段")
    return learning_origin(db, body["site"], body["account"])


def handle(store, body):
    with store.connection() as db:
        db.execute("BEGIN" if body.get("action") in ("status", "recoveries") else "BEGIN IMMEDIATE")
        _check_scope(store, db, body)
        if body.get("action") == "recoveries":
            return _recoveries(store, db, body)
        origin = _validate(db, body)
        blocked = bool(block_reason(db))
        if blocked and body["action"] not in ("status", "discard"):
            raise ValueError("账号正在接管或需要处理冲突")
        key = store.scope["id"], body["account"], body["site"], body["device"]
        row = db.execute("""SELECT revision,data FROM directory.phone_lessons
                         WHERE topic=? AND account=? AND site=? AND device=?""", key).fetchone()
        lesson, revision = (json.loads(row["data"]), row["revision"]) if row else ({}, 0)
        review = phone_review.stamp(store, db, "lesson", body["site"], body["device"], origin,
                                    lesson_board.generation(db, lesson))
        extra = {}
        if body["action"] == "status":
            extra["review"] = review
        else:
            phone_review.require(body, review)
        if body["action"] != "status" and (type(body["revision"]) is not int or body["revision"] != revision):
            raise ValueError("已有更新的教学记录，请刷新")
        if body["action"] in lesson_board.ACTIONS:
            extra = lesson_board.apply(store, db, key, lesson, body)
        elif body["action"] != "status":
            lesson = (lesson_board.cancel(store, db, key, lesson, body["app"])
                      if body["action"] == "boardCancel" else _next(body, lesson))
            revision += 1
            db.execute("""INSERT INTO directory.phone_lessons VALUES (?,?,?,?,?,?)
                ON CONFLICT(topic,account,site,device) DO UPDATE SET revision=excluded.revision,data=excluded.data""",
                       (*key, revision, json.dumps(lesson)))
        return {"stage": lesson.get("stage", "none"), "revision": revision, "origin": origin, "blocked": blocked,
                "permission": "none", **lesson_board.view(db, key, lesson, inspect=body["action"] == "status"), **extra,
                **{k: lesson[k] for k in ("app", "mode", "login", "queries") if k in lesson}}

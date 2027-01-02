"""Opt-in local reading list. The renderer alone keeps the literal unsaved article paths."""
from datetime import datetime, UTC
import time
import uuid

from .policy import local_day
from .recycle_materials import blocked

FIELDS = {
    "article_list_open": {"revision", "batch", "path"},
    "article_list_go": {"revision", "batch", "path", "attempt"},
    "article_list_landed": {"revision", "batch", "path", "attempt"},
    "article_list_clear": {"revision", "batch"},
}
STALE = "待读清单、账号或网站授权已变化，请重新搜索"


def enabled(lesson):
    article = lesson.get("article", {})
    return bool(article.get("rule") and article.get("passes") == 2 and not article.get("blocked"))


def clear(lesson):
    lesson.pop("picked", None)
    lesson.get("booking", {}).pop("shortlist", None)


def supersede(lesson, recent):
    group = lesson.get("booking", {})
    if "shortlist" not in group:
        return
    # A later result can be a control, even though its old URL looked public.
    for slot in group["shortlist"]:
        slot["paths"] = {path: key for path, key in slot["paths"].items() if key not in recent["items"]}


def remember(lesson, booking, recent, paths, choices):
    from .article_lessons import _hash
    if not booking or "shortlist" not in booking:
        return
    eligible = {}
    for choice in choices:
        if choice.get("saved") is False:
            index = choice["index"]
            eligible[_hash(lesson, paths[index])] = recent["items"][index]
            choice["listed_at"] = booking["at"]
    if eligible:
        booking["shortlist"].append({"at": booking["at"], "paths": eligible,
                                     "observed": recent["observed"], "token": recent["token"]})


def _group(store, db, lesson, body):
    from . import search_schedule
    group = lesson.get("booking", {})
    stamp = search_schedule.now()
    policy = search_schedule._settings(db)
    day = local_day(policy, datetime.fromtimestamp(stamp, UTC))
    if ("shortlist" not in group or group["day"] != day or not enabled(lesson)
            or group["session"] != body["session"] or group["state"] not in ("success", "cancelled")
            or group["review"] != search_schedule._review(store, db, body["session"], lesson, body["revision"], day)):
        raise ValueError(STALE)
    return group


def _candidate(store, db, group, lesson, body, origin):
    from .article_lessons import PATH, _hash
    from .phone_articles import _digest, _match, _prepare
    path = body["path"]
    match = PATH.fullmatch(path) if isinstance(path, str) else None
    if not match or match[1] != lesson["article"]["rule"]["route"]:
        raise ValueError(STALE)
    key = _hash(lesson, path)
    slot = next((row for row in reversed(group["shortlist"]) if key in row["paths"]), None)
    if not slot or not group["completed"] or slot["at"] == group["completed"][-1]["at"]:
        raise ValueError(STALE)
    url = origin + path
    ready = _prepare(store, db, body["site"])
    if blocked(db, url) or _match(store, db, {"site": body["site"], "address": _digest(url)}, ready):
        raise ValueError("该网址已入库或不再采集，请到来源素材库核对")
    return slot, key, _hash(lesson, match[1].replace("/", "-") + "_" + match[2])


def handle(store, db, lesson, body, window, origin):
    from .article_lessons import _hash, scope_stamp
    from .article_navigation import navigate
    from .search_lesson_versions import require_idle
    group = _group(store, db, lesson, body)
    if group["batch"] != body["batch"]:
        raise ValueError(STALE)
    if body["action"] == "article_list_clear":
        require_idle(db, (store.scope["id"], body["account"], body["site"]), lesson)
        clear(lesson)
        return {"cleared": True}
    slot, key, target = _candidate(store, db, group, lesson, body, origin)
    reply = navigate(store, db, lesson, body, window, slot, key, time.time() + 15, listed=True)
    if body["action"] == "article_list_open":
        lesson.pop("recent", None)
        lesson.pop("picked", None)
    if reply["opening"] == "landed":
        # Store a new, exact-path read context outside 'recent'. An old backend
        # must never mistake this navigation receipt for a new search.
        ticket = "picked-" + uuid.uuid4().hex
        lesson["picked"] = dict(token=_hash(lesson, ticket), path_hash=key, items=[target],
                                origin_token=slot["token"], observed=slot["observed"],
                                expires=time.time() + 300, scope=scope_stamp(store, db, body["session"]))
        reply.update(reading=ticket, listed_at=slot["at"])
    return reply


def context(store, db, lesson, body):
    from .article_lessons import _hash
    search = body["search"]
    if not isinstance(search, str) or not search.startswith("picked-"):
        return lesson.get("recent")
    _group(store, db, lesson, body)
    picked = lesson.get("picked")
    if not picked or body["action"] not in ("article_begin", "article_observe", "article_finish", "article_save", "article_receipt"):
        raise ValueError(STALE)
    if body["action"] == "article_begin" and (body["mode"] != "read" or body.get("guard_version") != 1):
        raise ValueError(STALE)
    if "path" in body and (not isinstance(body["path"], str) or _hash(lesson, body["path"]) != picked["path_hash"]):
        raise ValueError(STALE)
    return picked

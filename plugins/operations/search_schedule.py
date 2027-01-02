"""One explicit, same-day search approval. Only its originating foreground window holds the ticket."""
from datetime import UTC, datetime, timedelta
import json
import re
from time import time as now
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import search_materials, search_reading, search_series, web_control
from .operator_memory import identity
from .policy import stored_policy

FIELDS = {
    **search_materials.FIELDS,
    "schedule_series": {"revision", "keyword", "times", "review"},
    "schedule_reading": {"revision", "keyword", "times", "review"},
    "schedule_next": {"revision", "keyword", "mode", "ticket", "guard_version"},
    "schedule_create": {"revision", "keyword", "at", "review"},
    "schedule_abandon": {"revision", "request_id", "review"},
    "schedule_cancel": {"revision", "id"},
    "schedule_begin": {"revision", "keyword", "mode", "ticket", "guard_version"},
}
CREATE = {"schedule_create", "schedule_series", "schedule_reading"}
MANAGE = CREATE | {"schedule_cancel", "schedule_abandon"}
STALE = "预约或授权条件已变化，请重新核对今日搜索"
LABELS = {"waiting": "等待原窗口执行", "running": "执行中", "expired": "已过期，未补跑",
          "cancelled": "已取消", "failed": "未完成", "blocked": "条件变化，已停止", "takeover": "已接管",
          "paused": "已暂停", "unknown": "结果未确认，请勿重复执行"}


def _settings(db):
    raw = db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]
    return stored_policy(json.loads(raw))


def _review(store, db, session, lesson, revision, day):
    from .article_lessons import scope_stamp
    return identity(scope_stamp(store, db, session), web_control.revision(store, db),
                    revision, lesson["rule"], lesson.get("version", 1), day)


def public(item, stamp):
    result = {key: item[key] for key in ("id", "day", "at", "due", "state", "count", "matched") if key in item}
    if stamp >= item["until"]:
        if item["state"] == "waiting":
            result["state"] = "expired"
        elif item["state"] == "running":
            result["state"] = "unknown"
    search_series.project(item, result)
    if "shortlist" in item:
        result["list_group"] = item["batch"]
        result["list_expires"] = item["list_expires"]
    return result


def timing(store, db, session, lesson, revision):
    if not session or lesson.get("passes") != 2 or not lesson.get("rule"):
        return {}
    policy = _settings(db)
    if not policy["enabled"] or policy["paused"] or not policy["modules"]["research"]:
        return {}
    stamp = now()
    local = datetime.fromtimestamp(stamp, ZoneInfo(policy["timezone"]))
    day = local.date().isoformat()
    item = lesson.get("booking", {})
    context = _review(store, db, session, lesson, revision, day)
    info = dict(day=day, zone=policy["timezone"], start=policy["work_start"], end=policy["work_end"],
                series_limit=search_series.MAX_TIMES, supports_list=search_reading.enabled(lesson), supports_abandon=True,
                slots=policy["times"]["research"], review=identity(context, item.get("id"), item.get("state")))
    if item and item["day"] == day:
        info["booking"] = public(item, stamp)
        if info["booking"]["state"] == "waiting" and item["review"] != context and item["session"] == session:
            info["booking"]["state"] = "blocked"
    return {"timing": info}


def _due(info, at):
    if (not isinstance(at, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at)
            or not info["start"] <= at < info["end"]):
        raise ValueError("请选择主题工作时段内的时间")
    zone = ZoneInfo(info["zone"])
    planned = datetime.fromisoformat(info["day"] + "T" + at).replace(tzinfo=zone)
    # A missing or repeated local minute does not identify a unique dispatch.
    if planned.utcoffset() != planned.replace(fold=1).utcoffset() or planned.timestamp() <= now():
        raise ValueError("请选择今天尚未到达且明确的时间")
    return int(planned.timestamp())


def _creation_key(item, body):
    request = body["request_id"]
    if not isinstance(request, str) or not re.fullmatch(r"[a-f0-9]{32}", request):
        raise ValueError(STALE)
    return identity("create", item["id"], body["session"], body["worker"], body["review"], request)


def _withdraw(body, lesson):
    item = lesson.get("booking")
    if not item or item["state"] != "waiting":
        raise ValueError(STALE)
    if body["action"] == "schedule_abandon":
        if item.get("cleanup") != _creation_key(item, body):
            raise ValueError(STALE)
    elif item["id"] != body["id"]:
        raise ValueError(STALE)
    stop_waiting(lesson)
    return {}


def manage(store, db, body, lesson):
    from .search_lessons import _input
    from .search_lesson_versions import require_idle

    if body["action"] not in CREATE:
        return _withdraw(body, lesson)
    info = timing(store, db, body["session"], lesson, body["revision"]).get("timing")
    if not info or body["review"] != info["review"] or web_control.block_reason(db):
        raise ValueError(STALE)
    if info.get("booking", {}).get("state") in ("waiting", "running"):
        raise ValueError("已有预约，请先取消或等待结束")
    require_idle(db, (store.scope["id"], body["account"], body["site"]), lesson)
    _input({**body, "mode": "search"}, lesson)
    if body["action"] in ("schedule_series", "schedule_reading"):
        first, *remaining = search_series.slots(body["times"], info)
        at, due = first["at"], first["due"]
    else:
        at, due, remaining = body["at"], _due(info, body["at"]), []
    ticket = uuid4().hex
    context = _review(store, db, body["session"], lesson, body["revision"], info["day"])
    item = dict(id=uuid4().hex, batch=uuid4().hex, day=info["day"], at=at, due=due, until=due + 60,
                state="waiting", session=body["session"], review=context)
    if "request_id" in body:
        item["cleanup"] = _creation_key(item, body)
    if body["action"] == "schedule_reading":
        if not info["supports_list"]:
            raise ValueError(STALE)
        item["shortlist"] = []
        local = datetime.fromisoformat(info["day"]).replace(tzinfo=ZoneInfo(info["zone"]))
        item["list_expires"] = int((local + timedelta(days=1)).timestamp())
    if remaining:
        search_series.initialize(lesson, item, body["keyword"], ticket, remaining)
    else:
        item["proof"] = identity(ticket, body["keyword"], context, due)
    lesson.pop("picked", None)
    lesson["booking"] = item
    return {"ticket": ticket, **({"request_id": body["request_id"]} if "request_id" in body else {})}


def _current(store, db, item, lesson, revision, session):
    from .daily_tasks import period
    policy = _settings(db)
    local, working = period(policy, datetime.fromtimestamp(now(), UTC))
    if (not working or not policy["enabled"] or policy["paused"] or not policy["modules"]["research"]
            or web_control.block_reason(db) or not item or item["session"] != session
            or not item["due"] <= now() < item["until"] or not lesson.get("rule")
            or item["review"] != _review(store, db, session, lesson, revision, local.date().isoformat())):
        raise ValueError(STALE)


def consume(store, db, body, lesson):
    item = lesson.get("booking")
    _current(store, db, item, lesson, body["revision"], body["session"])
    if (item["state"] != "waiting" or body["mode"] != "search"
            or not isinstance(body["ticket"], str) or len(body["ticket"]) != 32
            or not search_series.valid(lesson, item, body)):
        raise ValueError(STALE)
    item.pop("proof")
    item.pop("cleanup", None)
    item.update(state="running", until=now() + 30)


def _prefix(lesson):
    if "shortlist" in lesson["booking"]:
        return "reading_"
    return "series_" if lesson["pending"].get("series") else "timed_"


def recheck(store, db, body, lesson):
    pending = lesson.get("pending", {})
    if not pending.get("scheduled"):
        return
    item = lesson.get("booking")
    _current(store, db, item, lesson, body["revision"], pending["session"])
    if item["id"] != pending["scheduled"] or item["state"] != "running":
        raise ValueError(STALE)
    # A downgraded client must not consume a scheduled gate as an ordinary one.
    prefix = _prefix(lesson)
    if not pending["next"].startswith(prefix):
        raise ValueError(STALE)
    pending["next"] = pending["next"].removeprefix(prefix)


def protect(lesson):
    pending = lesson.get("pending", {})
    if pending.get("scheduled"):
        prefix = _prefix(lesson)
        if not pending["next"].startswith(prefix):
            pending["next"] = prefix + pending["next"]


def stop_waiting(lesson):
    item = lesson.get("booking")
    if item and item["state"] == "waiting":
        item.update(state="cancelled")
        search_series.clear(item)


def notes(store, db, day):
    scope = store.scope
    rows = db.execute("""SELECT json_extract(data,'$.booking') FROM directory.search_lessons
        WHERE topic=? AND account=? AND json_extract(data,'$.booking.day')=?
        ORDER BY json_extract(data,'$.booking.due')""", (scope["id"], scope["account"], day))
    lines = []
    for row in rows:
        item = public(json.loads(row[0]), now())
        state = item["state"]
        if "completed" in item:
            parts = search_series.summary(item)
            if state != "success":
                parts.insert(len(item["completed"]), item["at"] + " " + LABELS[state])
            lines.append("分时预约搜索 · " + "。".join(parts) + "。")
        else:
            label = f"收到 {item['count']} 条结果" if state == "success" else LABELS[state]
            lines.append(f"预约搜索 · {item['at']} · {label}。")
    return lines

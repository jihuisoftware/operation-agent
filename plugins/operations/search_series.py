"""Bounded foreground searches. Only an accepted result can unlock the following time."""
from itertools import pairwise
from uuid import uuid4

from .operator_memory import identity

MAX_TIMES = 12  # Same cap as one module's daily time table.
STOPPED = {"empty": "未找到结果", "unchanged": "没有新增作品", "late": "已错过下一时段"}


def slots(times, info):
    from .search_schedule import _due

    if not isinstance(times, list) or not 2 <= len(times) <= MAX_TIMES:
        raise ValueError("请为今天选择 2 至 12 个不同的搜索时间")
    values = [{"at": at, "due": _due(info, at)} for at in times]
    if any(right["due"] <= left["due"] for left, right in pairwise(values)):
        raise ValueError("请按先后顺序选择不同的搜索时间")
    return values


def _proof(item, ticket, term):
    # Keep grants distinct from old single-search confirmations, even for the first slot.
    protocol = "search-reading" if "shortlist" in item else "search-series"
    return identity(protocol, ticket, term, item["review"], item["id"], item["due"], item["remaining"])


def initialize(lesson, item, keyword, ticket, remaining):
    item.update(term=identity(lesson["salt"], keyword), remaining=remaining, completed=[], seen=[])
    item["proof"] = _proof(item, ticket, item["term"])


def valid(lesson, item, body):
    if "completed" in item:
        return (body["action"] == "schedule_next" and
                item["proof"] == _proof(item, body["ticket"], identity(lesson["salt"], body["keyword"])))
    return (body["action"] == "schedule_begin" and
            item["proof"] == identity(body["ticket"], body["keyword"], item["review"], item["due"]))


def clear(item):
    for field in ("proof", "seen", "remaining", "term", "cleanup"):
        item.pop(field, None)


def project(item, result):
    if "completed" not in item:
        return
    result["completed"] = item["completed"]
    live = result["state"] in ("waiting", "running")
    result["remaining"] = [row["at"] for row in item.get("remaining", [])] if live else []
    if "stopped" in item:
        result["stopped"] = item["stopped"]


def _successor_key(lesson, item, body):
    # Bind to the new slot too, even if an older build later rotates it without clearing this field.
    return identity("successor", lesson["salt"], item["id"], body["worker"], body["attempt"])


def lost_receipt(lesson, body):
    item = lesson.get("booking")
    return (item and item["state"] == "waiting" and item.get("cleanup") == _successor_key(lesson, item, body))


def advance(lesson, body, stamp, choices):
    item = lesson["booking"]
    ids = body["ids"]
    seen = set(item["seen"])
    hits = [identity(lesson["salt"], key) for key in ids]
    added = len(set(hits) - seen)
    row = {"at": item["at"], "count": len(ids)}
    if item["completed"]:
        row["added"] = added
        for choice in choices:
            choice["added"] = hits[choice["index"]] not in seen
    item["completed"].append(row)
    if not item["remaining"]:
        clear(item)
        return {}
    slot = item["remaining"][0]
    if not added or slot["due"] <= stamp:
        item["stopped"] = "late" if added else "unchanged" if ids else "empty"
        clear(item)
        return {}
    # Never expose future tickets on status, lost responses, or cancelled attempts.
    ticket = uuid4().hex
    previous = item["id"]
    item.pop("count")
    item["remaining"].pop(0)
    item.update(**slot, id=uuid4().hex, until=slot["due"] + 60, state="waiting", seen=sorted(seen.union(hits)))
    item["cleanup"] = _successor_key(lesson, item, body)
    item["proof"] = _proof(item, ticket, item["term"])
    return {"ticket": ticket, "previous_id": previous}


def summary(item):
    parts = []
    for hit in item["completed"]:
        text = f"{hit['at']} 收到 {hit['count']} 条结果"
        if "added" in hit:
            text += f"，新增 {hit['added']} 条"
        parts.append(text)
    if item.get("stopped"):
        parts.append(STOPPED[item["stopped"]] + "，已停止后续预约")
    if item["remaining"]:
        parts.append("后续 " + "、".join(item["remaining"]))
    return parts

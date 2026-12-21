"""Count phone collaboration by original notification, never as an automated write."""
from collections import Counter
from datetime import UTC, datetime
from itertools import groupby
import json

from ..policy import local_day

EVENTS = ("phone_assigned", "phone_preview", "phone_edited", "phone_returned", "phone_reply", "phone_reply_verified")
FIELDS = ("involved", "assigned", "requested", "displayed", "returned", "reported", "verified", "input_verified", "held")


def record(db, event, at):
    if event["event"] not in EVENTS:
        return event
    # A later timezone change must not move a recorded decision across report days.
    policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
    day = local_day(policy, datetime.fromisoformat(at))
    if event["event"] in ("phone_reply", "phone_reply_verified"):
        # Closing the original message and adding this anonymous terminal receipt are one transaction.
        data = {"day": day, "verified": event["event"] == "phone_reply_verified"}
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,'phone_reply_result',?)", (at, json.dumps(data)))
    return {**event, "operating_day": day}


def _events(store, db):
    if not store.workspace or not db.execute(
            "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'").fetchone():
        return ()
    # Project just the transition metadata. A history can contain multiple proposals and receipts.
    return db.execute("""SELECT m.id,m.status,json_extract(e.value,'$.event') AS action,
                           json_extract(e.value,'$.at') AS at,json_extract(e.value,'$.operating_day') AS day,
                           json_extract(e.value,'$.displayed') AS displayed
                    FROM directory.inbound_messages m JOIN json_each(m.history) e
                    WHERE m.topic=? AND m.kind='reply' AND json_extract(e.value,'$.event') IN
                      (SELECT value FROM json_each(?)) ORDER BY m.id,e.key""", (store.scope["id"], json.dumps(EVENTS)))


def _time(value):
    try:
        at = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return at if at.tzinfo else None


def _message(rows, day, policy):
    seen = set()
    held = edited = False
    start = None
    for row in rows:
        action = row["action"]
        at = _time(row["at"])
        # Pre-dating versions only recorded UTC timestamps.
        when = row["day"] or (local_day(policy, at) if at else None)
        if action == "phone_assigned":
            start = at
            edited = False
        if action == "phone_edited":
            edited = True
        if not when or when > day:
            continue
        if action in ("phone_assigned", "phone_returned", "phone_reply", "phone_reply_verified"):
            held = action == "phone_assigned"
        if when != day:
            continue
        seen.add("involved")
        if action == "phone_preview":
            seen.add("displayed" if row["displayed"] else "requested")
        elif action == "phone_reply_verified":
            seen.add("verified")
            if edited:
                seen.add("input_verified")
        elif action != "phone_edited":
            seen.add({"phone_assigned":"assigned", "phone_returned":"returned", "phone_reply":"reported"}[action])
    if held:
        seen.add("held")
    return seen, start


def report(store, db, day, policy, now):
    counts = Counter()
    pending = {"total": 0, "oldest": None, "untimed": 0}
    for (message, status), rows in groupby(_events(store, db), key=lambda row: (row["id"], row["status"])):
        seen, start = _message(rows, day, policy)
        counts.update(seen)
        if status != "phone_assigned":
            continue
        pending["total"] += 1
        seconds = (now - start).total_seconds() if start else -1
        if seconds < 0:
            pending["untimed"] += 1
        elif pending["oldest"] is None or pending["oldest"]["seconds"] < seconds:
            pending["oldest"] = {"id": message, "seconds": seconds}
    return {"activity": {key: counts[key] for key in FIELDS}, "pending": pending}


def snapshot(scope, policy):
    # A phone decision belongs to the topic, not an arbitrary manual or debug batch.
    if scope.batch or not scope.store.workspace:
        return {}, None
    with scope.store.connection() as db:
        db.execute("BEGIN")
        cursor = db.execute("SELECT coalesce(max(id),0) FROM events WHERE kind='phone_reply_result'").fetchone()[0]
        activity = report(scope.store, db, scope.day, policy, datetime.now(UTC))["activity"]
    return (activity if activity["involved"] or activity["held"] else {}), cursor


def attach(data, activity, cursor):
    if cursor is not None:
        data["phone_receipt_cursor"] = cursor
    if activity:
        data["phone_replies"] = activity
        data["headline"] += f"，手机协作网页核实 {activity['verified']} 条，人工登记 {activity['reported']} 条"


def supplement(db, report):
    cursor = report.get("phone_receipt_cursor")
    if type(cursor) is not int:
        return ""
    total, verified = db.execute("""SELECT count(*),sum(json_extract(data,'$.verified')) FROM events
                                   WHERE id>? AND kind='phone_reply_result' AND json_extract(data,'$.day')=?""",
                                 (cursor, report["day"])).fetchone()
    if not total:
        return ""
    return f"\n\n### 补充手机回复记录\n\n生成后本运营日新增网页核实 {verified} 条，新增人工登记 {total - verified} 条。"


def lines(activity):
    if not activity:
        return []
    return ["", "## 手机协作回复", "",
            f"当日涉及 {activity['involved']} 条评论，手机接手 {activity['assigned']} 条，交还网页 {activity['returned']} 条。",
            f"请求预览 {activity['requested']} 条，核实手机已显示 {activity['displayed']} 条。",
            f"网页核实 {activity['verified']} 条，其中按手机输入核实 {activity['input_verified']} 条。人工登记 {activity['reported']} 条。",
            f"截至该日仍由手机接手 {activity['held']} 条。各项按原评论去重，不能相加。仅预览和人工登记不计入网页核实。"]

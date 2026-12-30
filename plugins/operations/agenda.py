"""Read the selected topic's calendar. Only recorded slots have exact times."""

from datetime import UTC, datetime, timedelta
import json

from . import daily_tasks
from .content_library import FILTERS, JOIN
from .execution_pause import load
from .manual import LABELS
from .operator_plan import day_tasks
from .plan_reruns import day_owner
from .publication_status import PLATFORM_PUBLISHED_SQL


def _receipts(db, runs, start, end):
    if not any(row["stage"] in daily_tasks.INBOX for row in runs.values()):
        return
    # Do not copy notification bodies or account credentials into the calendar.
    rows = db.execute("""
        SELECT r.id, c.kind, json_extract(c.payload,'$.readonly_inventory') AS inventory,
          json_extract(c.payload,'$.platform') AS platform,
          json_extract(c.result,'$.notification_counts') AS counts,
          (SELECT sum(json_array_length(value)) FROM json_each(c.result,'$.groups') WHERE type='array') AS items,
          json_extract(c.result,'$.error_code') AS code, substr(json_extract(c.result,'$.error'),1,500) AS error,
          EXISTS(SELECT 1 FROM json_each(c.result,'$.failures')) AS partial
        FROM commands c JOIN runs r ON r.id=json_extract(c.payload,'$.run_id')
        WHERE r.day BETWEEN ? AND ? AND r.stage IN ('dm','follow') AND c.kind IN ('inbox','account')
        ORDER BY c.rowid""", (start, end))
    for row in rows:
        platform = {"notifications": "xiaohongshu", "zhihu_notifications": "zhihu",
                    "weibo_notifications": "weibo", "site_notifications": row["platform"]}.get(row["inventory"])
        if not platform and row["kind"] == "inbox":
            platform = row["platform"] or "xiaohongshu"
        if not platform or row["id"] not in runs:
            continue
        counts = json.loads(row["counts"]) if row["counts"] else {}
        count = sum(counts.values()) if counts else row["items"]
        if count is None and not (row["code"] or row["error"] or row["partial"]):
            continue
        runs[row["id"]]["receipts"].append({
            "platform": platform, "count": count, "code": row["code"], "error": row["error"],
            "partial": bool(row["partial"]),
        })


def _runs(store, db, days, zone, today, version):
    entries = {}
    for row in db.execute("""
        SELECT id,stage,day,state,started,substr(detail,1,1200) AS detail FROM runs
        WHERE day BETWEEN ? AND ? AND slot NOT LIKE 'debug:%' ORDER BY started,rowid""", (days[0], days[-1])):
        time = datetime.fromisoformat(row["started"]).astimezone(zone)
        entry = dict(row, time=time.strftime("%H:%M"), label=LABELS.get(row["stage"], "其他任务"), receipts=[])
        if row["state"] == "paused" and row["day"] == today and row["stage"] == "peer_study":
            pause = load(store, row["id"], db)
            if (pause and pause["state"] == "paused" and pause["version"] == version
                    and not pause.get("manual_run_id") and not pause.get("inherited")
                    and pause["error_code"] == "COMMAND_EXPIRED"):
                entry["resume_revision"] = pause["revision"]
        entries[row["id"]] = entry
    _receipts(db, entries, days[0], days[-1])
    return list(entries.values())


def _queue(db, days, zone):
    rows = db.execute("SELECT c.id,json_extract(c.data,'$.title'),json_extract(r.data,'$.publish_at'),"
                      "json_extract(r.data,'$.state') " + JOIN + " AND " + FILTERS["pending"])
    releases, waiting = [], 0
    for identity, title, stamp, state in rows:
        if state == "waiting_slot":
            waiting += 1
        if state != "scheduled" or not stamp:
            continue
        at = datetime.fromisoformat(stamp).astimezone(zone)
        day = at.date().isoformat()
        if day in days:
            releases.append({"id": identity, "title": title, "day": day, "time": at.strftime("%H:%M")})
    return sorted(releases, key=lambda item: (item["day"], item["time"])), waiting


def agenda(store, offset=0, now=None):
    if not -520 <= offset <= 520:
        raise ValueError("请在前后十年内选择日期")
    now = now or datetime.now(UTC)
    version, policy = store.policy()
    local, opened = daily_tasks.period(policy, now)
    today = local.date().isoformat()
    monday = local.date() - timedelta(days=local.weekday()) + timedelta(weeks=offset)
    days = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    window = daily_tasks.window_state(store, policy, local, opened)
    modules = policy["modules"]
    deadline = policy["deadline"][:10] if policy["deadline"] else ""
    next_poll = daily_tasks.next_poll(policy, today, now, opened) if modules["dm"] and window["enabled"] else None
    if next_poll and deadline and next_poll[:10] > deadline:
        next_poll = None
    with store.connection() as db:
        db.execute("BEGIN")
        replaced = bool(day_owner(db, today))
        tasks = list(day_tasks(store, db, today, version, policy, now)) if not offset else []
        runs = _runs(store, db, days, local.tzinfo, today, version)
        releases, waiting = _queue(db, days, local.tzinfo)
        published = db.execute("SELECT count(*) FROM actions WHERE day=? AND kind='publish' AND " +
                               PLATFORM_PUBLISHED_SQL, (today,)).fetchone()[0]
        comments = db.execute("SELECT count(*) FROM actions WHERE day=? AND kind='comment' AND "
                              "state IN ('confirmed','published')", (today,)).fetchone()[0]
    return {
        "replaced": replaced, "tasks": tasks, "epoch": store.scope["run_epoch"],
        **window, "today": today, "days": days, "runs": runs, "releases": releases, "waiting": waiting,
        "topic": store.scope["name"] if store.scope["name"] != "未设置主题" else policy["topic"], "window": [policy["work_start"], policy["work_end"]], "deadline": deadline,
        "modules": [key for key, selected in modules.items() if selected],
        "drafts": len(daily_tasks.manuscripts(store, today)[0]), "goal": policy["draft_goal"],
        "published": published, "comments": comments, "comment_limit": policy["limits"]["comment"],
        "publish_limit": policy["limits"]["publish"], "next_poll": None if replaced else next_poll, "interval": policy["inbox_interval"],
        "open": opened, "online": store.online(), "configured": policy["enabled"], "version": version,
    }

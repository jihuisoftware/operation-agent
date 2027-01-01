"""Inexpensive, topic-scoped evidence for the home dashboard and daily guidance."""

from datetime import UTC, datetime
import json
import re

from .business_folders import binding, online
from .publication_status import UNVERIFIED_PUBLICATION_SQL
from .execution import carryover
from .policy import local_day, stored_policy
from .daily_tasks import period
from . import dispatch_status, storage_locks
from .manual import LABELS


def folder_blocker(store, db):
    if not store.workspace:
        return None
    scope = store.scope
    folder = binding(store.workspace, scope["business_id"])
    if not folder:
        return None
    try:
        online(folder)
    except (ValueError, OSError):
        return {
            "kind": "folder",
            "stage": "",
            "detail": "业务工作文件夹离线或已移动",
            "at": None,
        }
    failed = db.execute(
        """SELECT 1 FROM directory.business_files WHERE business_id=?
        AND topic IN ('',?) AND state='pending' AND detail!='' LIMIT 1""",
        (scope["business_id"], scope["id"]),
    ).fetchone()
    if failed:
        return {
            "kind": "files",
            "stage": "",
            "detail": "有业务文件写入失败",
            "at": None,
        }
    return None


def legacy_model_rejection(stage, detail):
    # Legacy ledger rows have no typed origin. On mixed web/model stages require
    # the provider token diagnostic, not a website's HTTP authorization status.
    if stage not in {"organize", "industry", "analytics", "topics", "content", "report"} and "该令牌状态不可用" not in detail:
        return False
    return bool(re.search(r"(?i)(?:error code|http|status(?: code)?)[: =]+401\b|\b401 unauthorized", detail))


def current_blocker(store, db, policy, now):
    local, opened = period(policy, now)
    day = local.date().isoformat()
    if (
        not opened
        or not policy["enabled"]
        or policy["paused"]
        or (policy["deadline"] and day > policy["deadline"][:10])
    ):
        return None
    if store.workspace:
        scope = store.scope
        if scope["archived"] or scope["business_archived"] or scope["paused"]:
            return None
        problem = folder_blocker(store, db)
        if problem:
            return problem
    from .model_auth import active, verified_since
    auth = active(store, db)
    if auth:
        return auth
    rows = db.execute(
        """SELECT stage,state,detail,coalesce(ended,started) AS at FROM runs
        WHERE day=? AND slot NOT LIKE 'debug:%' ORDER BY rowid DESC""",
        (day,),
    )
    seen = set()
    fallback = None
    for stage, state, detail, at in rows:
        if stage in seen or not policy["modules"].get(stage):
            continue
        seen.add(stage)
        if state not in ("failed", "needs_attention", "interrupted"):
            continue
        if legacy_model_rejection(stage, detail or "") and not verified_since(store, db, at):
            return {
                "kind": "providers",
                "stage": stage,
                "detail": LABELS.get(stage, stage) + "：模型凭据不可用",
                "at": at,
            }
        if fallback is None:
            fallback = {
                "kind": "task_detail",
                "stage": stage,
                "detail": LABELS.get(stage, stage) + "需要处理",
                "at": at,
            }
    return fallback


def topic_row(directory, topic, now):
    store = directory.store(topic["business_id"], topic["id"])
    with store.connection() as db:
        db.execute("BEGIN")
        version,raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        policy = stored_policy(json.loads(raw))
        counts = dict(db.execute("SELECT kind,count(*) FROM objects GROUP BY kind"))
        running = [
            dict(r) for r in db.execute("SELECT * FROM runs WHERE state='running'")
        ]
        latest = db.execute(
            "SELECT * FROM runs ORDER BY started DESC LIMIT 1"
        ).fetchone()
        debug_running = db.execute(
            "SELECT count(*) FROM objects WHERE kind='debug_run' AND json_extract(data,'$.state')='running'"
        ).fetchone()[0]
        pending, oldest = db.execute(
            f"SELECT count(*),min(day) FROM actions WHERE kind='publish' AND {UNVERIFIED_PUBLICATION_SQL}"
        ).fetchone()
        outstanding = carryover.summary(store, db, policy, local_day(policy, now))
        # Release the inbox snapshot before checking the external work folder.
        db.commit()
        from .plan_reruns import latest as latest_rerun
        rerun = latest_rerun(db)
        blocker = current_blocker(store, db, policy, now)
        from . import daily_close
        gaps = daily_close.summary(store, db, now)
    return {
        **topic,
        "business_paused": bool(store.scope["paused"]),
        "business_archived": bool(store.scope["business_archived"]),
        "version": version,
        "enabled": policy["enabled"],
        "paused": policy["paused"] or directory.blocked(store.scope),
        "counts": counts,
        "running": running,
        "latest": dict(latest) if latest else None,
        "debug_running": debug_running,
        "waiting_window": not period(policy, now)[1],
        "blocker": blocker,
        "report_gaps": gaps,
        "rerun": rerun,
        "unverified": {"count": pending, "oldest_day": oldest},
        "carryover": outstanding,
    }


def summary(directory):
    now = datetime.now(UTC)
    items = []
    catalog = directory.catalog()
    reports = dispatch_status.reports(directory, catalog)
    waits = storage_locks.TopicWait()
    for topic in catalog["topics"]:
        try:
            with waits.opening():
                row = topic_row(directory, topic, now)
        except dispatch_status.TOPIC_ERRORS as exc:
            row = {**topic, "unavailable": True, "counts": {}, "running": []}
            if storage_locks.busy(exc):
                row["busy"] = True
        if topic["id"] in reports and topic["business_id"] == catalog["current_business_id"]:
            row["dispatch"] = reports[topic["id"]]
        items.append(row)
    return {"items": items}

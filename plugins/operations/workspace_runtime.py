"""One Cron dispatcher, durable per-topic manual requests and fair topic rotation."""

from datetime import UTC, datetime
import json
import logging
import sqlite3

from .model_budget_ledger import TokenBudgetReached


def _current_store(directory, topic, stores, epoch):
    from .operator_targets import synchronize as synchronize_login
    from .workspace_resources import synchronize as synchronize_resources

    store = stores.get(topic["id"])
    if store is None:
        store = directory.store(topic["business_id"], topic["id"])
    if store.scope["run_epoch"] != epoch or directory.blocked(store.scope):
        return None
    if topic["id"] in stores:
        # Another topic may have changed login evidence or shared resources during its tick.
        with store.connection() as db:
            synchronize_login(store, db)
            changed = synchronize_resources(store, db)
        if changed:
            from .progress import sync_plan

            sync_plan(store)
    return store


def dispatch(now=None):
    from .workspaces import Workspaces, bind_scope
    from .runtime import tick
    from .scheduling import waiting_for_wake

    directory = Workspaces()
    from .recycle import expire
    expire(directory)
    catalog = directory.catalog()
    topics = [
        t
        for t in catalog["topics"]
        if not t["archived"] and t["business_id"] == catalog["current_business_id"]
    ]
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if waiting_for_wake(db):
            return json.dumps([
                {"business_id": t["business_id"], "topic_id": t["id"], "name": t["name"],
                 "state": "pending", "detail": "检测到系统睡眠，等待唤醒稳定后再调度"}
                for t in topics
            ], ensure_ascii=False)
        row = db.execute("SELECT data FROM preferences WHERE id='cursor'").fetchone()
        cursor = int(row[0]) if row else 0
        db.execute(
            "INSERT OR REPLACE INTO preferences VALUES ('cursor',?)", (str(cursor + 1),)
        )
    now = now or datetime.now(UTC)
    stores = {}
    if topics:
        start = cursor % len(topics)
        topics = topics[start:] + topics[:start]
        from .business_strategy import coordinate

        coordinate(directory, catalog, topics, now, stores=stores)
    reserved = False
    results = []
    for topic in topics:
        with bind_scope(topic["business_id"], topic["id"]):
            try:
                store = _current_store(directory, topic, stores, catalog["run_epoch"])
            except (ValueError, sqlite3.Error, OSError) as exc:
                logging.getLogger(__name__).exception(
                    "Topic unavailable: %s", topic["id"]
                )
                results.append(
                    {
                        "business_id": topic["business_id"],
                        "topic_id": topic["id"],
                        "name": topic["name"],
                        "state": "failed",
                        "detail": str(exc),
                    }
                )
                continue
            if store is None:
                continue
            with directory.connection() as db:
                request = db.execute(
                    "SELECT * FROM requests WHERE topic_id=? AND state IN ('pending','running') ORDER BY rowid LIMIT 1",
                    (topic["id"],),
                ).fetchone()
                if request:
                    db.execute(
                        "UPDATE requests SET state='running' WHERE id=? AND topic_id=?",
                        (request["id"], topic["id"]),
                    )
            store.defer_optional = reserved
            try:
                detail = tick(
                    store,
                    now,
                    request_id=request["id"] if request else None,
                    scheduled=True,
                )
                state = (
                    "pending"
                    if detail in {"已有运营任务执行中", "手动批次执行中"}
                    else "completed"
                )
            except TokenBudgetReached as exc:
                detail, state = str(exc), "pending"
            except Exception as exc:
                logging.getLogger(__name__).exception(
                    "Topic dispatcher failed: %s", topic["id"]
                )
                detail, state = str(exc), "failed"
                store.event("dispatcher_error", {"error": detail})
            reserved = reserved or getattr(store, "claimed_optional", False)
            if request:
                with directory.connection() as db:
                    db.execute(
                        "UPDATE requests SET state=?,detail=? WHERE id=? AND topic_id=? AND state='running'",
                        (state, detail, request["id"], topic["id"]),
                    )
            results.append(
                {
                    "business_id": topic["business_id"],
                    "topic_id": topic["id"],
                    "name": topic["name"],
                    "state": state,
                    "detail": detail,
                }
            )
    return json.dumps(results, ensure_ascii=False)


def request_run(store, request_id):
    from .workspace_execution import check_running

    check_running(store)
    from .policy import local_day

    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
        raise ValueError("执行请求 ID 无效")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        from .business_run import active

        if not active(store, db):
            raise ValueError("业务已停止")
        if db.execute(
            "SELECT 1 FROM plan_reruns WHERE state IN ('pending','running') AND day=?",
            (local_day(store.policy()[1]),),
        ).fetchone():
            raise ValueError("已有整套计划重跑批次，请等待当前批次结束")
        db.execute(
            "INSERT OR IGNORE INTO directory.requests(id,topic_id,kind) VALUES (?,?,'manual')",
            (request_id, store.scope["id"]),
        )

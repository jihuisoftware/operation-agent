"""One Cron dispatcher, durable per-topic manual requests and fair topic rotation."""

from contextlib import ExitStack
from datetime import UTC, datetime
import json
import logging
import time

from . import dispatch_status, storage_locks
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
    previous = dispatch_status.reports(directory, catalog)
    waits = storage_locks.TopicWait()
    for topic in topics:
        with bind_scope(topic["business_id"], topic["id"]):
            try:
                with waits.opening():
                    store = _current_store(directory, topic, stores, catalog["run_epoch"])
            except dispatch_status.TOPIC_ERRORS as exc:
                if storage_locks.busy(exc):
                    state = "pending"
                    detail = dispatch_status.postponed(directory, topic, catalog["run_epoch"], cursor)
                else:
                    logging.getLogger(__name__).exception("Topic unavailable: %s", topic["id"])
                    state = "failed"
                    detail = dispatch_status.failed(directory, topic, catalog["run_epoch"], cursor, exc)
            else:
                if store is None:
                    continue
                store.defer_optional = reserved
                state, detail = _run_topic(store, topic, now, cursor, waits)
                reserved = reserved or getattr(store, "claimed_optional", False)
                if previous.get(topic["id"], {}).get("state") == "blocked" and state == "completed":
                    dispatch_status.completed(store, topic, cursor)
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


def _owns_lease(store, db, token):
    from .business_run import active

    return active(store, db) and db.execute(
        "SELECT 1 FROM leases WHERE id='account' AND token=? AND expires>?", (token, time.time())
    ).fetchone() is not None


def _claim(store, request_id, token):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not _owns_lease(store, db, token):
            return False
        return db.execute("""UPDATE directory.requests SET state='running' WHERE topic_id=? AND id=?
             AND state IN ('pending','running')""", (store.scope["id"], request_id)).rowcount


def _settle(store, request_id, token, state, detail):
    # The owner records the result before releasing the lease. A competing
    # dispatcher that merely observed a busy topic must not reopen this row.
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not _owns_lease(store, db, token):
            return False
        return db.execute("""UPDATE directory.requests SET state=?,detail=? WHERE topic_id=? AND id=?
             AND state='running'""", (state, detail, store.scope["id"], request_id)).rowcount


def _run_topic(store, topic, now, cursor, waits):
    from .runtime import BUSY, execution_lease, leased_step

    directory, epoch = store.workspace, store.scope["run_epoch"]
    request_id = None
    token = None
    try:
        with ExitStack() as execution:
            # Short waits stop at admission. Settlement and release need their
            # normal timeout even if an earlier topic used the entire budget.
            with waits.opening():
                with directory.connection() as db:
                    request = db.execute("""SELECT id FROM requests WHERE topic_id=? AND state IN ('pending','running')
                                         ORDER BY rowid LIMIT 1""", (topic["id"],)).fetchone()
                request_id = request["id"] if request else None
                token = execution.enter_context(execution_lease(store, now))
            if not token:
                return "pending", BUSY
            if request_id and not _claim(store, request_id, token):
                return "pending", "手动请求或执行权已变化，等待下次调度"
            try:
                state, detail = leased_step(store, now, request_id, scheduled=True)
            except TokenBudgetReached as exc:
                state, detail = "pending", str(exc)
            except Exception as exc:
                logging.getLogger(__name__).exception("Topic dispatcher failed: %s", topic["id"])
                state, detail = "failed", dispatch_status.failed(directory, topic, epoch, cursor, exc, store)
            if request_id and not _settle(store, request_id, token, state, detail):
                return "pending", "本轮执行权已变化，等待核对原批次记录"
            return state, detail
    except dispatch_status.TOPIC_ERRORS as exc:
        if token is None and storage_locks.busy(exc):
            return "pending", dispatch_status.postponed(directory, topic, epoch, cursor)
        logging.getLogger(__name__).exception("Topic lease or receipt unavailable: %s", topic["id"])
        detail = dispatch_status.failed(directory, topic, epoch, cursor, exc, store)
        if request_id and token is None:
            with store.workspace.connection() as db:
                db.execute("""UPDATE requests SET state='failed',detail=?
                           WHERE topic_id=? AND id=? AND state='pending'""", (detail, topic["id"], request_id))
        return "failed", detail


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

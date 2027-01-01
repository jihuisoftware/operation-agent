"""Real topic locks must not turn a scheduler tick into a failed or replayed business action."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from contextvars import copy_context
import sqlite3
from threading import Event

import pytest

from plugins.operations import workspace_runtime
from plugins.operations.store import Store
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_daily_close as close
from tests.plugins import test_operations_dispatch_isolation as isolation

topic = close.topic


def locked_call(locks, operation, *args):
    # Keep every competing transaction until the caller returns. Release before joining on failure.
    with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as stack:
        for path, mode in locks:
            writer = stack.enter_context(closing(sqlite3.connect(path)))
            writer.execute("BEGIN " + mode)
        return pool.submit(copy_context().run, operation, *args).result(timeout=4)


def test_busy_topics_do_not_delay_overnight_close_or_duplicate_a_saved_report(topic):
    healthy = isolation.peers(topic)
    blocked = [topic]
    for i in range(3):
        business = topic.scope["business_id"]
        added = topic.workspace.create(f"夜间栏目{i}", business=business)
        sibling = topic.workspace.store(business, added["topic_id"])
        close.enable(sibling)
        blocked.append(sibling)
    for store in [healthy, *blocked]:
        close.closing(store)
    saved = close.report.daily_report(topic, close.DAY)
    locks = [(store.path, "EXCLUSIVE" if index % 2 == 0 else "IMMEDIATE") for index, store in enumerate(blocked)]
    result = locked_call(locks, isolation.dispatch, close.MORNING)
    assert result[healthy.scope["id"]]["state"] == "completed"
    assert len(healthy.objects("report")) == 1
    for store in blocked:
        row = result[store.scope["id"]]
        assert row["state"] == "pending" and "数据库正忙" in row["detail"]
    cards = isolation.cards()
    for store in blocked:
        status = cards[store.scope["id"]]["dispatch"]
        assert status["reason"] == "busy" and status["failures"] == 1
    for _ in range(2):
        isolation.dispatch(close.MORNING)
    restored = isolation.cards()
    for store in [healthy, *blocked]:
        report, = store.objects("report")
        assert report["id"] == saved["id"] and report["topic_id"] == store.scope["id"]
        assert close.notices(store) == [report["id"]]
        assert len(store.objects("report_detail")) == 1
        if store is not healthy:
            assert restored[store.scope["id"]]["dispatch"]["state"] == "recovered"
        assert not store.objects("manual_run")
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert close.runs(topic) == [(close.DAY, "report", "completed")]


def test_summary_returns_other_topics_while_one_cannot_open(topic):
    healthy = isolation.peers(topic)
    cards = locked_call([(topic.path, "EXCLUSIVE")], isolation.cards)
    busy = cards[topic.scope["id"]]
    assert busy["unavailable"] and busy["busy"] and not busy.get("dispatch")
    assert cards[healthy.scope["id"]]["enabled"]
    assert not isolation.cards()[topic.scope["id"]].get("unavailable")


def test_lock_at_lease_admission_keeps_manual_request_pending_and_retryable(topic, monkeypatch):
    healthy = isolation.peers(topic)
    workspace_runtime.request_run(topic, "manual-close")
    original = Store.lease
    with closing(sqlite3.connect(topic.path, check_same_thread=False)) as writer:
        def compete(store, token, *args, **kwargs):
            if store.path == topic.path:
                writer.execute("BEGIN IMMEDIATE")
            return original(store, token, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Store, "lease", compete)
            result = isolation.dispatch(close.CLOSE)
        assert writer.in_transaction
    assert result[topic.scope["id"]]["state"] == "pending"
    assert result[healthy.scope["id"]]["state"] == "completed"
    with topic.workspace.connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='manual-close'").fetchone()[0] == "pending"
    assert not topic.objects("manual_run") and not close.runs(topic)
    for _ in range(3):
        isolation.dispatch(close.CLOSE)
    with Workspaces().connection() as db:
        assert db.execute("SELECT state FROM requests WHERE id='manual-close'").fetchone()[0] == "completed"
    batch, = topic.objects("manual_run")
    assert batch["id"] == "manual:manual-close"
    assert sorted(row["id"] for row in topic.objects("report")) == [
        f"report:{close.DAY}", f"report:{close.DAY}:manual:manual-close",
    ]


def test_busy_after_execution_keeps_normal_receipt_timeout_and_never_reopens_manual_work(topic, monkeypatch):
    workspace_runtime.request_run(topic, "once")
    settle = workspace_runtime._settle
    started = Event()
    with ThreadPoolExecutor(max_workers=1) as pool, closing(
        sqlite3.connect(topic.path, check_same_thread=False)
    ) as writer:
        def delayed(*args):
            writer.execute("BEGIN IMMEDIATE")
            started.set()
            return settle(*args)

        monkeypatch.setattr(workspace_runtime, "_settle", delayed)
        pending = pool.submit(copy_context().run, isolation.dispatch, close.CLOSE)
        assert started.wait(timeout=6)
        with pytest.raises(TimeoutError):
            pending.result(timeout=1.5)
        writer.rollback()
        assert pending.result(timeout=6)[topic.scope["id"]]["state"] == "completed"
    with topic.connection() as db:
        assert db.execute("SELECT state FROM directory.requests WHERE id='once'").fetchone()[0] == "completed"
        assert not db.execute("SELECT 1 FROM leases WHERE id='account'").fetchone()
    assert [r["id"] for r in topic.objects("report")] == [f"report:{close.DAY}:manual:once"]

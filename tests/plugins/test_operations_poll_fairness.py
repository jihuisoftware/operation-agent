"""T17. Busy heartbeats must not spend the turn of a topic with eligible work."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading
import time

import pytest

from plugins.operations import login_status, workspace_broker
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_workspace_accounts import account_topics


def poll(directory, store, worker="web", *, busy=False, wake=False):
    return workspace_broker.poll(directory, store.scope["account"], worker, busy, wake_only=wake,
                                 read_protocol=2, write_protocol=1)


def test_busy_heartbeats_cannot_starve_the_other_topic_even_across_restart(tmp_path):
    directory, (hot, cold) = account_topics(tmp_path)
    first = hot.enqueue("account", {})
    waiting = cold.enqueue("account", {})
    command = poll(directory, hot)["command"]
    assert command["id"] == first
    assert not poll(directory, hot, "watcher", busy=True)["command"]
    hot.acknowledge(first, "web", {"state": "logged_out"})
    hot.enqueue("account", {})
    next_command = poll(Workspaces(tmp_path), hot)["command"]
    assert next_command["id"] == waiting
    assert next_command["scope"]["topic_id"] == cold.scope["id"]


def test_a_new_idle_window_has_its_own_login_heartbeat_without_borrowing_another(tmp_path):
    directory, stores = account_topics(tmp_path)
    poll(directory, stores[0], "first", busy=True)
    reply = poll(directory, stores[0], "second", busy=True)
    assert set(reply["heartbeat_topics"]) == {s.scope["id"] for s in stores}
    for store in stores:
        assert login_status.catalog(store, "second")["worker_online"]
        assert not login_status.catalog(store, "unseen")["worker_online"]
        assert store.online()


def test_a_warm_idle_broker_sees_a_committed_queue_immediately_and_claims_once(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    poll(directory, a)
    poll(directory, b, "next")
    command = b.enqueue("account", {})
    start = threading.Barrier(3, timeout=15)

    def worker(index):
        start.wait()
        return poll(directory, a, "view-" + str(index))["command"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(worker, range(3)))
    assert [row["id"] for row in replies if row] == [command]
    assert not poll(directory, a)["command"]


def test_eight_ready_topics_each_receive_a_turn_despite_a_hot_source_and_mixed_busy_workers(tmp_path):
    directory, pair = account_topics(tmp_path)
    stores = list(pair)
    for i in range(6):
        scope = directory.create("方向" + str(i), business=pair[0].scope["business_id"])
        store = directory.store(scope["business_id"], scope["topic_id"])
        store.configure(pair[0].policy()[1], store.policy()[0])
        stores.append(store)
    for store in stores:
        store.enqueue("account", {})
    workers = ("first", "second", "third")
    handled = []
    for i in range(8):
        worker = workers[i % 3]
        item = poll(directory, stores[0], worker)["command"]
        topic = item["scope"]["topic_id"]
        handled.append(topic)
        for j in range(7):
            assert not poll(directory, stores[0], workers[(i + j) % 3], busy=True)["command"]
        owner = next(store for store in stores if store.scope["id"] == topic)
        owner.acknowledge(item["id"], worker, {"state": "logged_out"})
        if owner is stores[0]:
            owner.enqueue("account", {})
    assert handled == [store.scope["id"] for store in stores]


def test_cached_topic_receipts_are_refreshed_on_new_reports_and_notices(tmp_path):
    directory, (first, second) = account_topics(tmp_path)
    assert not poll(directory, first)["latest_report"]
    report = second.put("report", {"day": "2026-12-20", "markdown": "不应返回报告正文"})
    second.event("publication_notice", {"action_id": "only", "platform": "published"})
    for worker in ("first", "second"):
        reply = poll(directory, first, worker)
        assert reply["latest_report"]["record_id"] == report
        assert reply["latest_report"]["scope"]["topic_id"] == second.scope["id"]
        assert "不应返回报告正文" not in str(reply)
        notice, = reply["publication_notices"]
        assert notice["action_id"] == "only" and notice["scope"]["topic_id"] == second.scope["id"]
    with second.connection() as db:
        db.execute("DELETE FROM events WHERE kind='publication_notice'")
        db.execute("DELETE FROM objects WHERE kind='report'")
    reply = poll(directory, first)
    assert reply["publication_notices"] == [] and reply["latest_report"] is None


def test_cancel_is_visible_only_to_the_active_command_owner(tmp_path):
    directory, (first, second) = account_topics(tmp_path)
    poll(directory, first)
    second.manual_run_id = "debug:testing"
    key = second.enqueue("account", {})
    assert poll(directory, first)["command"]["id"] == key
    second.put("batch_cancel", {}, "batch-cancel:debug:testing")
    assert poll(directory, first, "other", busy=True)["cancel_commands"] == []
    assert poll(directory, first, busy=True)["cancel_commands"] == [key]


def test_cached_ordinary_heartbeat_is_removed_when_the_window_becomes_wake_only(tmp_path):
    directory, stores = account_topics(tmp_path)
    poll(directory, stores[0], "one")
    poll(directory, stores[0], "two")
    for worker in ("one", "two"):
        poll(directory, stores[0], worker, busy=True, wake=True)
    for store in stores:
        assert not store.online()
        assert login_status.catalog(store, "two")["worker_online"]
    poll(directory, stores[0], "two")
    for store in stores:
        assert store.online()


def test_rollback_of_a_claim_does_not_consume_the_waiting_turn(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    key = a.enqueue("account", {})
    b.enqueue("account", {})
    with directory.connection() as db:
        db.execute("""CREATE TRIGGER stop_claim AFTER INSERT ON broker_turns
                      BEGIN SELECT RAISE(ABORT,'interrupted turn'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted turn"):
        poll(directory, a)
    with directory.connection() as db:
        db.execute("DROP TRIGGER stop_claim")
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert poll(directory, a)["command"]["id"] == key


def test_old_writer_without_signals_is_found_by_the_next_sweep(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    poll(directory, a)
    with sqlite3.connect(b.path) as legacy:
        legacy.execute("INSERT INTO commands VALUES ('old',NULL,'account','{}','queued',NULL,?,'{}')", (time.time() + 60,))
    with directory.connection() as db:
        db.execute("UPDATE broker_topics SET checked=0")
    assert poll(directory, a)["command"]["id"] == "old"


def test_expired_sweep_rechecks_every_topic_with_bounded_connections(tmp_path, monkeypatch):
    directory, pair = account_topics(tmp_path)
    stores = list(pair)
    for i in range(6):
        scope = directory.create(f"复查{i}", business=pair[0].scope["business_id"])
        stores.append(directory.store(scope["business_id"], scope["topic_id"]))
    poll(directory, pair[0])
    with directory.connection() as db:
        db.execute("UPDATE broker_topics SET checked=0")
    # Idle sweeps still have to refresh the old per-topic worker projection.
    connect = sqlite3.connect
    opened = []

    def observe(path, *args, **kwargs):
        opened.append(path)
        return connect(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", observe)
        reply = poll(directory, stores[0], "next")
    assert len(reply["heartbeat_topics"]) == len(stores) and not reply["command"]
    for store in stores:
        with store.connection() as db:
            assert db.execute("SELECT 1 FROM workers WHERE id='next'").fetchone()
    # Budget per topic includes scope resolution, schema, recovery and heartbeat.
    assert len(opened) <= 2 + 4 * len(stores)


def test_second_idle_terminal_and_hot_claim_do_not_wait_for_a_locked_idle_topic(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    poll(directory, a, "warm")
    with ThreadPoolExecutor(max_workers=1) as pool, sqlite3.connect(a.path) as maintenance:
        maintenance.execute("BEGIN EXCLUSIVE")
        try:
            idle = pool.submit(poll, directory, b, "second").result(timeout=3)
            assert not idle["command"] and set(idle["heartbeat_topics"]) == {a.scope["id"], b.scope["id"]}
            item = b.enqueue("account", {})
            result = pool.submit(poll, directory, b, "third").result(timeout=3)
            assert result["command"]["id"] == item
        finally:
            maintenance.rollback()


def test_a_cached_topic_does_not_keep_the_user_online_after_all_workers_expire(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    poll(directory, a, "warm")
    poll(directory, b, "other", busy=True)
    with directory.connection() as db:
        db.execute("UPDATE broker_workers SET seen=0")
    for store in (a, b):
        with store.connection() as db:
            db.execute("UPDATE workers SET seen=0")
        assert not store.online()
        assert not login_status.catalog(store, "other")["worker_online"]


def test_a_different_business_gets_neither_old_notices_nor_old_heartbeat(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    b.event("publication_notice", {"action_id": "old", "platform": "published"})
    assert poll(directory, a)["publication_notices"]
    selected = directory.create("新业务")
    other = directory.store(selected["business_id"], selected["topic_id"])
    assert other.scope["account"] == a.scope["account"]
    assert not other.online()
    result = poll(directory, other, "fresh")
    assert result["heartbeat_topics"] == [other.scope["id"]]
    assert not result["publication_notices"]
    assert not login_status.catalog(other, "web")["worker_online"]

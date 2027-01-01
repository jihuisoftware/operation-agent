"""SQLite contention between the heartbeat, claim and response must not strand work."""
from contextlib import closing, contextmanager
import sqlite3

import pytest

from plugins.operations import kanban_receipts, workspace_broker
from plugins.operations.store import Store
from tests.plugins import test_operations_worker_http as http
from tests.plugins import test_operations_write_attempts as writes

workers = http.workers
topic = writes.topic


def test_winning_topic_does_not_reopen_another_fresh_queue_until_its_turn(workers):
    client, directory, (first, sibling), path, body = workers
    assert not client.post(path, json=body).json()["command"]
    ready = first.enqueue("account", {})
    waiting = sibling.enqueue("account", {})
    with directory.connection() as db:
        assert db.execute("SELECT count(*) FROM broker_topics WHERE queued=1").fetchone()[0] == 2
    with closing(sqlite3.connect(sibling.path)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        result = client.post(path, json=body).json()
        assert result["command"]["id"] == ready
        assert not result.get("heartbeat_issues")
        assert result["heartbeat_topics"] == [first.scope["id"], sibling.scope["id"]]
    first.acknowledge(ready, body["worker"], {"state": "logged_out"})
    assert client.post(path, json=body).json()["command"]["id"] == waiting


def test_cached_peer_is_rechecked_if_the_first_queue_has_no_compatible_job(workers):
    client, _, (first, sibling), path, body = workers
    assert not client.post(path, json=body).json()["command"]
    first.enqueue("account", {"readonly_inventory": "site_editor"})
    waiting = sibling.enqueue("account", {})
    result = client.post(path, json=body).json()
    assert result["command"]["id"] == waiting
    assert not result.get("heartbeat_issues")
    sibling.acknowledge(waiting, body["worker"], {"state": "logged_out"})
    assert not client.post(path, json=body).json()["command"]


@pytest.mark.parametrize("mode", ["IMMEDIATE", "EXCLUSIVE"])
def test_topic_locked_after_heartbeat_yields_to_ready_peer_without_spending_its_turn(workers, monkeypatch, mode):
    client, directory, (first, next_topic), path, body = workers
    waiting = first.enqueue("account", {})
    ready = next_topic.enqueue("account", {})
    original = kanban_receipts.sync

    with closing(sqlite3.connect(first.path, check_same_thread=False)) as writer:
        def maintenance(store, changed):
            original(store, changed)
            if store.path == first.path and not writer.in_transaction:
                writer.execute("BEGIN " + mode)

        with monkeypatch.context() as patch:
            patch.setattr(kanban_receipts, "sync", maintenance)
            response = client.post(path, json=body)
        assert writer.in_transaction
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["heartbeat_issues"]["topics"] == [{"topic_id": first.scope["id"], "reason": "busy"}]
        assert result["command"]["id"] == ready
        assert writer.execute("SELECT state FROM commands WHERE id=?", (waiting,)).fetchone() == ("queued",)
        with directory.connection() as db:
            assert db.execute("SELECT serial FROM broker_turns").fetchone()[0] == 1

    assert not client.post(path, json=dict(body, worker="other")).json()["command"]
    next_topic.acknowledge(ready, body["worker"], {"state": "logged_out"})
    resumed = client.post(path, json=body).json()
    assert not resumed.get("heartbeat_issues") and resumed["command"]["id"] == waiting
    first.acknowledge(waiting, body["worker"], {"state": "logged_out"})
    assert not client.post(path, json=body).json()["command"]


def test_directory_lock_immediately_after_publish_claim_cannot_hide_the_committed_grant(topic, monkeypatch):
    original = Store.connection
    with closing(sqlite3.connect(topic.workspace.path, timeout=0)) as writer:
        @contextmanager
        def after_commit(store):
            with original(store) as db:
                yield db
            if store.path != topic.path or writer.in_transaction:
                return
            lease = writer.execute("SELECT command_id FROM account_leases WHERE worker='web'").fetchone()
            if lease:
                writer.execute("BEGIN EXCLUSIVE")

        with monkeypatch.context() as patch:
            patch.setattr(Store, "connection", after_commit)
            result = writes.poll(topic)
        assert writer.in_transaction
        command = result["command"]
        assert command["kind"] == "publish"
        assert command["write_attempt"]["endpoint_id"] == result["read_endpoint"]["id"]
        assert not result["write_block"] and "write_owner" not in result
        assert writer.execute("SELECT command_id FROM account_leases").fetchone() == (command["id"],)

    assert not writes.poll(topic, "other")["command"]
    assert writes.grant(topic, command)["operation"] == "publish.post"
    with pytest.raises(ValueError):
        writes.grant(topic, command)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1


def _locked_status(*args, **kwargs):
    raise sqlite3.OperationalError("database is locked")


def test_status_failure_rolls_back_the_publish_attempt_and_both_leases(topic, monkeypatch):
    from plugins.operations.execution import writes as execution_writes
    from plugins.operations.workspaces import Workspaces

    with topic.connection() as db:
        key, = db.execute("SELECT id FROM commands WHERE state='queued'").fetchone()
    with monkeypatch.context() as patch:
        patch.setattr(execution_writes, "busy_status", _locked_status)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            writes.poll(topic)
    with topic.connection() as db:
        assert db.execute("SELECT state FROM commands WHERE id=?", (key,)).fetchone()[0] == "queued"
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert not db.execute("SELECT 1 FROM directory.principal_leases").fetchone()
        assert not db.execute("SELECT 1 FROM directory.broker_turns").fetchone()
        assert not db.execute("SELECT 1 FROM write_attempts UNION ALL SELECT 1 FROM write_permits").fetchone()
    restarted = Workspaces().store()
    command = writes.poll(restarted)["command"]
    assert command["id"] == key
    assert writes.grant(restarted, command)["operation"] == "publish.post"
    assert not writes.poll(topic, "other")["command"]


def test_aborted_refresh_does_not_publish_an_expired_report_to_another_window(workers, monkeypatch):
    from plugins.operations.execution import writes as execution_writes
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_heartbeat_isolation import _reject_heartbeat

    client, directory, (healthy, broken), path, body = workers
    report = broken.put("report", {"day": "2026-12-31"})
    assert workspace_broker.poll(directory, body["account_id"], "warm", True)["latest_report"]["record_id"] == report
    with directory.connection() as db:
        db.execute("UPDATE broker_topics SET checked=0")
    _reject_heartbeat(broken)
    key = healthy.enqueue("account", {})

    with monkeypatch.context() as patch:
        patch.setattr(execution_writes, "busy_status", _locked_status)
        assert client.post(path, json=body).status_code == 503
    result = workspace_broker.poll(Workspaces(), body["account_id"], "another", False)
    assert result["latest_report"] is None
    assert result["heartbeat_topics"] == [healthy.scope["id"]]
    assert result["heartbeat_issues"]["topics"] == [{"topic_id": broken.scope["id"], "reason": "storage"}]
    assert result["command"]["id"] == key

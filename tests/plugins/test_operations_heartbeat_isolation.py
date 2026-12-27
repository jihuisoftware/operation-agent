"""A topic heartbeat failure must not strand a command in another topic."""
import pytest

from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.test_operations_poll_fairness import poll
from tests.plugins.test_operations_workspace_accounts import account_topics

topic = writes.topic


def _reject_heartbeat(store):
    with store.connection() as db:
        db.execute("""CREATE TRIGGER reject_presence BEFORE INSERT ON workers
                      BEGIN SELECT RAISE(ABORT, 'private database detail'); END""")


@pytest.mark.parametrize("broken_index", [0, 1], ids=["before_claim", "after_claim"])
def test_single_topic_heartbeat_failure_does_not_lose_or_reassign_a_claim(tmp_path, broken_index):
    directory, stores = account_topics(tmp_path)
    broken, healthy = stores[broken_index], stores[1 - broken_index]
    waiting = broken.enqueue("account", {})
    key = healthy.enqueue("account", {})
    _reject_heartbeat(broken)

    result = poll(directory, healthy)
    assert result["heartbeat_topics"] == [healthy.scope["id"]]
    assert result["heartbeat_issues"] == {
        "business_id": healthy.scope["business_id"],
        "epoch": healthy.scope["run_epoch"],
        "topics": [{"topic_id": broken.scope["id"], "reason": "storage"}],
    }
    assert "private database detail" not in str(result)
    assert result["command"]["id"] == key
    assert result["command"]["scope"]["topic_id"] == healthy.scope["id"]
    other = poll(Workspaces(tmp_path), healthy, "other")
    assert not other["command"]
    assert other["heartbeat_issues"] == result["heartbeat_issues"]
    with broken.connection() as db:
        assert db.execute("SELECT state FROM commands WHERE id=?", (waiting,)).fetchone()[0] == "queued"
        db.execute("DROP TRIGGER reject_presence")

    healthy.acknowledge(key, "web", {"state": "logged_out"})
    resumed = poll(Workspaces(tmp_path), healthy, "other")
    assert not resumed.get("heartbeat_issues")
    assert resumed["command"]["id"] == waiting
    assert resumed["command"]["scope"]["topic_id"] == broken.scope["id"]
    broken.acknowledge(waiting, "other", {"state": "logged_out"})
    assert not poll(directory, healthy)["command"]


def test_failed_sweep_does_not_lend_a_cached_report_or_heartbeat_to_another_window(tmp_path):
    directory, (a, b) = account_topics(tmp_path)
    report = b.put("report", {"day": "2026-12-26"})
    assert poll(directory, a)["latest_report"]["record_id"] == report
    with directory.connection() as db:
        db.execute("UPDATE broker_topics SET checked=0")
    _reject_heartbeat(b)
    for worker in ("one", "another"):
        result = poll(directory, a, worker)
        assert result["heartbeat_topics"] == [a.scope["id"]]
        assert result["latest_report"] is None
        assert result["heartbeat_issues"]["topics"] == [{"topic_id": b.scope["id"], "reason": "storage"}]

    with b.connection() as db:
        db.execute("DROP TRIGGER reject_presence")
    assert poll(directory, a, "recovered")["latest_report"]["record_id"] == report


def test_unavailable_writer_keeps_its_account_lease_and_single_grant_across_restart(topic):
    directory = topic.workspace
    scope = directory.create("同账号", business=topic.scope["business_id"])
    peer = directory.store(scope["business_id"], scope["topic_id"])
    command = writes.poll(topic)["command"]
    assert writes.grant(topic, command)["operation"] == "publish.post"
    waiting = peer.enqueue("account", {})
    _reject_heartbeat(topic)

    blocked = poll(Workspaces(), peer, "other")
    assert blocked["heartbeat_topics"] == [peer.scope["id"]]
    assert "占用" in blocked["write_block"]
    assert not blocked["command"] and "write_owner" not in blocked
    with topic.connection() as db:
        db.execute("DROP TRIGGER reject_presence")
    restored = poll(Workspaces(), peer, "other")
    assert not restored["command"] and not restored.get("heartbeat_issues")
    assert restored["write_owner"]["scope"]["topic_id"] == topic.scope["id"]
    with pytest.raises(ValueError):
        writes.grant(topic, command)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
    with peer.connection() as db:
        assert db.execute("SELECT state FROM commands WHERE id=?", (waiting,)).fetchone()[0] == "queued"

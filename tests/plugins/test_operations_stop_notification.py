"""A disconnected notification plan can be stopped only before any step gets a permit."""
import time

import pytest
from starlette.testclient import TestClient

from plugins.operations import messages, message_review, workspace_broker
from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_message_review import decide, prepare
from tests.plugins.test_operations_notification_handover import tick
from tests.plugins.test_operations_principal_ledger import login
from tests.plugins.test_operations_write_attempts import poll


@pytest.fixture
def notification(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Workspaces().store()

    def start(kind="reply", *, legacy=False):
        steps = ["like", "reply"] if kind == "reply" else ["follow"]
        _, ident = prepare(tmp_path, monkeypatch, kind, steps, store=store)
        login(store)
        for op in ("generate", "approve", "execute"):
            decide(store, ident, op)
        command = store.claim("web") if legacy else poll(store)["command"]
        assert not messages.detail(store, ident).get("lost_window")
        return store, ident, command

    return start


def reconnect(store, monkeypatch):
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)
    state = workspace_broker.poll(store.workspace, store.scope["account"], "other", True,
                                  read_protocol=2, write_protocol=1)
    assert state["write_block"] and not state["command"]


@pytest.mark.parametrize("kind", ["reply", "follow"])
def test_stopped_notification_needs_fresh_approval_and_cannot_be_sent_by_old_worker(notification, monkeypatch, kind):
    from hermes_cli import web_server

    store, ident, command = notification(kind)
    reconnect(store, monkeypatch)
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    path = "/api/plugins/operations/messages/" + ident
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        detail = client.get(path, params=scope).json()
        offer = detail["lost_window"]
        assert set(offer) == {"review", "fence"} and offer["fence"] == command["write_attempt"]["fence"]
        request = {"operation": "stop_preparation", "revision": detail["revision"], "review": offer["review"]}
        for fields in ({"revision": "stale"}, {"review": "wrong"}, {"step": "like"}):
            assert client.post(path, params=scope, json={**request, **fields}).status_code in (400, 409)
        assert client.post(path, params=scope, json=request).status_code == 200
        assert client.post(path, params=scope, json=request).status_code == 409
        fresh = client.get(path, params=scope).json()
    assert fresh["state"] == "review_pending" and fresh["flow_state"] == "review"
    assert not fresh["can_retry"] and not fresh.get("lost_window")
    assert fresh["proposal"] == detail["proposal"] and fresh["revision"] != detail["revision"]
    assert fresh["history"][-1]["event"] == "preparation_stopped"
    assert set(fresh["review_steps"].values()) == {"blocked"}
    assert store.command(command["id"])["result"]["submitted"] is False
    with pytest.raises(messages.Conflict):
        message_review.check_execution(store, command["id"], "web", submitting=True,
                                       step=fresh["proposal"]["actions"][0], write_attempt=command["write_attempt"])
    with pytest.raises(ValueError):
        store.acknowledge(command["id"], "web", {"state": "confirmed", "verified": {"reply": "late"}},
                          write_attempt=command["write_attempt"])
    with pytest.raises(messages.Conflict):
        decide(store, ident, "execute")
    tick(store)
    assert not poll(store, "other")["command"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.principal_leases UNION ALL SELECT 1 FROM directory.account_leases").fetchone()
        assert not db.execute("SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM operator.submissions").fetchone()
        assert db.execute("SELECT count(*) FROM directory.charges").fetchone()[0] == 1
    decide(store, ident, "approve")
    assert "review_steps" not in messages.detail(store, ident)
    decide(store, ident, "execute")
    assert poll(store, "other")["command"]["id"] != command["id"]


@pytest.mark.parametrize("case", ["legacy", "like", "reply", "reconnect", "changed_topic", "retry", "partial", "prior"])
def test_no_new_approval_for_uncertain_or_replaced_notification(notification, monkeypatch, case):
    store, ident, command = notification(legacy=case == "legacy")
    if case in ("like", "reply", "retry"):
        message_review.check_execution(store, command["id"], "web", submitting=True,
                                       step="like", write_attempt=command["write_attempt"])
    if case == "reply":
        message_review.check_execution(store, command["id"], "web", submitting=True,
                                       step="reply", write_attempt=command["write_attempt"])
    if case == "retry":
        store.acknowledge(command["id"], "web", {"state": "unknown", "verified": {"like": "已点赞"}},
                          write_attempt=command["write_attempt"])
        decide(store, ident, "verify_review")
        previous = poll(store)["command"]
        store.acknowledge(previous["id"], "web", {"state": "failed", "not_applied": ["reply"]})
        decide(store, ident, "retry_review")
        command = poll(store)["command"]
        assert command["payload"]["previously_verified"] == {"like": "已点赞"}
    reconnect(store, monkeypatch)
    detail = messages.detail(store, ident)
    review = detail["lost_window"]["review"]
    if case == "reconnect":
        assert review
        poll(store)
    elif case == "changed_topic":
        from plugins.operations.dashboard.workspace_api import selection
        assert review
        other = store.workspace.create("切换后", business=store.scope["business_id"])
        selection(other)
        selection({"business_id": store.scope["business_id"], "topic_id": store.scope["id"]})
    elif case in ("partial", "prior"):
        assert review
        with store.connection() as db:
            if case == "partial":
                db.execute("""UPDATE commands SET result='{"verified":{"like":"已核验"}}' WHERE id=?""", (command["id"],))
            else:
                db.execute("""INSERT INTO commands SELECT 'another',NULL,kind,payload,'unknown',worker,expires,'{}'
                              FROM commands WHERE id=?""", (command["id"],))
    else:
        assert review is None
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"operation": "stop_preparation",
                                           "revision": detail["revision"], "review": review})
    assert store.command(command["id"])["state"] == "running"
    assert messages.detail(store, ident)["state"] == "review_queued"


def test_stop_confirmation_cannot_be_reused_by_another_window_or_topic(notification, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    store, ident, command = notification()
    sibling = store.workspace.create("另一个主题", business=store.scope["business_id"])
    peer = store.workspace.store(sibling["business_id"], sibling["topic_id"])
    reconnect(store, monkeypatch)
    other = messages.detail(peer, ident, account_view=True)
    assert other["read_only"] and "lost_window" not in other
    detail = messages.detail(store, ident)
    body = dict(operation="stop_preparation", revision=detail["revision"], review=detail["lost_window"]["review"])
    with pytest.raises(ValueError):
        message_review.decide(peer, ident, body)

    def stop(_):
        try:
            return message_review.decide(store, ident, body)["ok"]
        except messages.Conflict:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(stop, range(2))) == [False, True]
    updated = messages.detail(store, ident)
    assert updated["state"] == "review_pending" and not updated.get("lost_window")
    assert sum(event["event"] == "preparation_stopped" for event in updated["history"]) == 1
    assert store.command(command["id"])["state"] == "done"

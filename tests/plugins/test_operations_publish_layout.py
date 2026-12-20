"""A changed publish surface cannot reuse an approval, even after reopening the business."""

import pytest
from starlette.testclient import TestClient

from plugins.operations import action_details, content_library, service
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_write_attempts as writes

topic = writes.topic
DRIFT = "PUBLISH_LAYOUT_CHANGED"


def held(db):
    return db.execute("SELECT count(*) FROM objects WHERE kind='block'").fetchone()[0]


@pytest.mark.parametrize("armed", [False, True])
def test_drift_survives_restart_and_can_only_resume_from_a_reviewed_publication(topic, armed):
    from hermes_cli import web_server

    command = writes.poll(topic)["command"]
    if armed:
        writes.grant(topic, command)
    result = {"state": "unknown" if armed else "blocked", "error_code": DRIFT, "error": "发布控件已变化",
              "dispatch_state": "submission_started" if armed else "read_only", "submitted": armed}
    topic.acknowledge(command["id"], "web", result, write_attempt=command["write_attempt"])
    store = Workspaces().store()
    with store.connection() as db:
        identity, state = db.execute("SELECT id,state FROM actions").fetchone()
        assert state == ("unknown" if armed else "blocked")
        assert held(db) == 1
    assert store.blocked("publish", 1) and not store.blocked("comment", 1)
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    url = f"/api/plugins/operations/actions/{identity}"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        resume = url + "/resume-publishing"

        def details():
            return client.get(url + "/detail", params=params).json()

        if armed:
            assert details()["publish_hold"] == {"pending": True, "review": None}
            assert client.post(resume, params=params, json={"review": None}).status_code == 400
            pending = client.post(url + "/check", params=params).json()
            assert store.command(pending["command_id"])["kind"] == "verify"
            service.resolve_action(store, identity, "confirmed_not_published", "核对了全部作品列表")
        assert not details()["can_retry"]
        card, = content_library.listing(store, filter="published", compact=True)["actions"]
        assert card["publish_pause"] and not card["can_retry"]
        with pytest.raises(ValueError, match="暂停"):
            service.retry_action(store, identity)
        original = details()["publish_hold"]
        assert not original["pending"] and original["review"]
        version, policy = store.policy()
        policy["goal"] = "新目标"
        version = store.configure(policy, version)
        assert store.blocked("publish", version)
        assert client.post(resume, params=params, json={"review": original["review"]}).status_code == 400
        body = {"review": details()["publish_hold"]["review"]}
        assert client.post(url + "/resume-comments", params=params, json=body).status_code == 400
        assert client.post(resume, params=params, json=body).status_code == 200
        assert client.post(resume, params=params, json=body).status_code == 400
    assert not action_details.detail(store, identity)["publish_hold"]
    card, = content_library.listing(store, filter="published", compact=True)["actions"]
    assert not card.get("publish_pause")
    with pytest.raises(ValueError):
        writes.grant(store, command)
    with store.connection() as db:
        assert held(db) == 0
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(armed)
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM events WHERE kind='capability_recovered'").fetchone()[0] == 1


@pytest.mark.parametrize("claimed", [False, True])
def test_existing_queued_and_claimed_manuscripts_cannot_receive_permits_under_hold(topic, claimed):
    command = writes.poll(topic)["command"] if claimed else None
    topic.put("block", {"kind": "publish", "version": 1, "error_code": DRIFT})
    if claimed:
        with pytest.raises(ValueError, match="暂停"):
            writes.grant(topic, command)
    else:
        assert not writes.poll(topic)["command"]
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()

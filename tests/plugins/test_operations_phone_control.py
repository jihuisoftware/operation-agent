"""Phone manual control is durable and never a browser heartbeat lease."""
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.testclient import TestClient

from plugins.operations import readiness, web_control
from plugins.operations.business_run import permit_submit
from plugins.operations.workspace_broker import poll
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action


@pytest.fixture
def owner(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    directory = Workspaces()
    store = directory.store()
    version, policy = store.policy()
    policy["modules"]["comments"] = True
    store.configure({**policy, "topic": "手机", "goal": "确认接管", "enabled": True}, version)
    return directory, store


def request(store, **override):
    return {"action": "pause", "id": str(uuid.uuid4()), "business": store.scope["business_id"],
            "topic": store.scope["id"], "account": store.scope["account"], "epoch": store.scope["run_epoch"], **override}


def test_http_ownership_survives_restart_web_task_and_stale_release(owner):
    from hermes_cli import web_server

    directory, store = owner
    route = "/api/plugins/operations/workspaces/phone-control"
    body = request(store)
    release = {"action": "release", "id": body["id"]}
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        for extra in [{"epoch": True}, {"epoch": 0}, {"account": "a" * 32}, {"serial": "not allowed"}]:
            assert client.post(route, json={**body, **extra}).status_code == 400
        for _ in range(2):
            result = client.post(route, json=body)
            assert result.status_code == 200, result.text
            assert result.json() == {"state": "held"}
        web_control.release_for_task(store)
        control = poll(Workspaces(), body["account"], "viewer", False, takeover=False, read_protocol=2)
        assert control["takeover"] == {"held": True, "owned": False, "phone": True}
        assert not control["read_endpoint"]["ready"] and not control["command"]
        assert body["id"] not in json.dumps(control)
        with pytest.raises(ValueError, match="手机"):
            readiness.takeover(store, "viewer", False)
        with store.connection() as db:
            assert "手机" in web_control.task_conflict(db)
        assert client.post(route, json=release).json()["state"] == "released"
        assert client.post(route, json=body).json()["state"] == "released"
        assert client.post(route, json=request(store)).json()["state"] == "held"
        assert client.post(route, json=release).json()["state"] == "released"
        assert poll(directory, body["account"], "viewer", False)["takeover"]["held"]


def test_drains_claim_and_existing_submit_before_release(owner):
    from plugins.operations.phone_control import control
    from plugins.operations.workspace_execution import observe_account, release_account

    directory, store = owner
    observe_account(store, dict(worker="viewer", platform="xiaohongshu", state="logged_in", account_id="me"))
    body = request(store)
    assert store.reserve_action(action(), 1)
    sent = store.claim("viewer")["id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, sent, "viewer", body["epoch"])
    assert control(directory, body)["state"] == "waiting"
    release = {"action": "release", "id": body["id"]}
    assert control(directory, release)["state"] == "waiting"
    with store.connection() as db:
        with pytest.raises(ValueError, match="手机"):
            permit_submit(store, db, sent, "viewer", body["epoch"])
        release_account(store, db, sent, "viewer")
    assert control(directory, release)["state"] == "waiting"
    with directory.connection() as db:
        db.execute("DELETE FROM operator.submissions")
    assert control(directory, release)["state"] == "released"
    with store.connection() as db:
        with pytest.raises(ValueError, match="手机"):
            permit_submit(store, db, sent, "viewer", body["epoch"])


def test_release_can_fence_a_delayed_pause_without_affecting_other_accounts(owner):
    from plugins.operations.phone_control import control

    directory, store = owner
    body = request(store)
    assert control(directory, {"action": "release", "id": body["id"]})["state"] == "released"
    assert control(directory, body)["state"] == "released"
    with store.connection() as db:
        assert not web_control.block_reason(db)
    readiness.takeover(store, "viewer", True)
    assert control(directory, request(store))["state"] == "occupied"
    readiness.takeover(store, "viewer", False)
    assert control(directory, request(store))["state"] == "held"
    assert control(directory, request(store))["state"] == "occupied"
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES ('other')")
        assert not web_control.reason_for_account(db, "other", prefix="")


def test_queued_write_is_not_replayed_after_a_short_phone_interruption(owner):
    from plugins.operations.phone_control import control, stamp

    directory, store = owner
    with store.connection() as db:
        payload = stamp(store, db, {"kind": "comment", "policy_version": store.policy()[0]})
        db.execute("INSERT INTO actions VALUES ('post','day',1,'comment','target','queued','{}','{}','date')")
        db.execute("INSERT INTO commands VALUES ('old','post','interact',?,'queued',NULL,?,'{}')",
                   (json.dumps(payload), time.time() + 60))
    body = request(store)
    assert control(directory, body)["state"] == "held"
    assert control(directory, {"action": "release", "id": body["id"]})["state"] == "released"
    assert store.claim("viewer", busy=False) is None
    assert store.command("old")["result"]["error_code"] == "PHONE_TAKEOVER"
    with store.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id='post'").fetchone()[0] == "blocked"
        assert stamp(store, db, {})["phone_revision"] > 0


def test_new_submit_needs_matching_account_observed_after_release(owner):
    from plugins.operations.phone_control import control, stamp
    from plugins.operations.workspace_execution import observe_account

    directory, store = owner
    body = request(store)
    login = {"worker": "viewer", "account_id": "me", "state": "logged_in", "platform": "xiaohongshu"}
    observe_account(store, login)
    assert control(directory, body)["state"] == "held"
    with store.connection() as db:
        with pytest.raises(ValueError, match="手机"):
            stamp(store, db, {})
    assert control(directory, {"action": "release", "id": body["id"]})["state"] == "released"
    with store.connection() as db:
        data = stamp(store, db, {"run_epoch": body["epoch"], "account_id": "me"})
        db.execute("INSERT INTO commands VALUES ('later',NULL,'publish',?,'running','viewer',?,'{}')",
                   (json.dumps(data), time.time() + 60))
        with pytest.raises(ValueError, match="登录"):
            permit_submit(store, db, "later", "viewer", body["epoch"])
        observe_account(store, {**login, "account_id": "other"}, db)
        with pytest.raises(ValueError, match="账号"):
            permit_submit(store, db, "later", "viewer", body["epoch"])
        observe_account(store, login, db)
        with pytest.raises(ValueError, match="终端"):
            permit_submit(store, db, "later", "viewer", body["epoch"])
        db.execute("UPDATE commands SET state='cancelled' WHERE id='later'")
    assert store.reserve_action(action(), 1)
    fresh = store.claim("viewer")["id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, fresh, "viewer", body["epoch"])
        assert db.execute("SELECT command FROM operator.submissions").fetchone()[0] == fresh


def test_two_phones_on_sibling_topics_cannot_both_claim_or_relink(owner):
    from plugins.operations.phone_control import control
    from plugins.operations.workspace_execution import link_account

    directory, original = owner
    created = directory.create("关联主题", business=original.scope["business_id"])
    sibling = directory.store(created["business_id"], created["topic_id"])
    first = directory.store(original.scope["business_id"], original.scope["id"])
    requests = [request(first), request(sibling)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(lambda body: control(directory, body)["state"], requests))
    assert sorted(states) == ["held", "occupied"]
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES ('independent')")
    with pytest.raises(ValueError, match="手机"):
        link_account(directory, first.scope["business_id"], "independent")
    for store in (first, sibling):
        with store.connection() as db:
            assert "手机" in web_control.block_reason(db, login_check=True)
    winner = requests[states.index("held")]
    assert control(directory, {"id": winner["id"], "action": "release"})["state"] == "released"

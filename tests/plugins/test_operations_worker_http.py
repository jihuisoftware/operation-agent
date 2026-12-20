"""The account poll must pay for one workspace, and never cache ownership across requests."""
from pathlib import Path
import sqlite3

import pytest
from starlette.testclient import TestClient

from plugins.operations import workspace_broker
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def workers(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    directory = Workspaces()
    first = directory.store()
    second = directory.create("另一个主题", business=first.scope["business_id"])
    other = directory.store(second["business_id"], second["topic_id"])
    for store in (first, other):
        version, policy = store.policy()
        policy["modules"]["research"] = True
        store.configure(dict(policy, enabled=True, paused=False, goal="轮转演练", topic=store.scope["name"]), version)
    path = "/api/plugins/operations/workspaces/worker/poll"
    body = dict(account_id=first.scope["account"], worker="window", operator_notices=True, read_protocol=2, write_protocol=1)
    with TestClient(web_server.app) as client:
        assert client.post(path, json=body).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        yield client, directory, (first, other), path, body


def test_idle_http_poll_opens_no_more_directory_databases_than_one_checked_broker_call(workers, monkeypatch):
    client, directory, stores, path, body = workers
    assert client.post(path, json=body).status_code == 200
    connect = sqlite3.connect
    opens = []

    def observe(file, *args, **kwargs):
        if isinstance(file, (Path, str)) and Path(file) in (directory.path, directory.operator_db):
            opens.append(Path(file).name)
        return connect(file, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", observe)
    direct = workspace_broker.poll(Workspaces(), body["account_id"], body["worker"], False,
                                   notify=True, read_protocol=2, write_protocol=1)
    budget = len(opens)
    opens.clear()
    reply = client.post(path, json=body)
    assert reply.status_code == 200
    assert set(reply.json()["heartbeat_topics"]) == set(direct["heartbeat_topics"]) == {s.scope["id"] for s in stores}
    assert 0 < len(opens) <= budget, (opens, budget)


def test_next_request_cannot_borrow_a_previous_profiles_account(workers, tmp_path):
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    client, directory, (first, _), path, body = workers
    assert client.post(path, json=body).status_code == 200
    waiting = first.enqueue("account", {})
    other = tmp_path / "second-profile"
    other.mkdir()
    (other / "config.yaml").write_text("{}")
    owner = set_hermes_home_override(other)
    try:
        foreign = Workspaces()
        assert foreign.root != directory.root
        assert client.post(path, json=body).status_code == 404
        assert client.post(path, json=dict(body, account_id=foreign.store().scope["account"])).status_code == 200
    finally:
        reset_hermes_home_override(owner)
    assert client.post(path, json=body).json()["command"]["id"] == waiting


def test_poll_refuses_foreign_scope_and_checks_migration_gate_on_every_call(workers):
    client, directory, (first, other), path, body = workers
    assert client.post(path, json=body).status_code == 200
    identity = other.enqueue("account", {})
    assert client.post(path, json=dict(body, account_id="missing")).status_code == 404
    assert client.post(path, params={"business_id": "foreign", "topic_id": other.scope["id"]}, json=body).status_code == 404
    with directory.connection() as db:
        db.execute("PRAGMA main.user_version=2")
    assert client.post(path, json=body).status_code == 409
    with directory.connection() as db:
        db.execute("PRAGMA main.user_version=1")
    command = client.post(path, json=body).json()["command"]
    assert command["id"] == identity and command["scope"]["topic_id"] == other.scope["id"]
    ack = "/api/plugins/operations/worker/ack"
    receipt = dict(id=identity, worker=body["worker"], result={"state": "logged_out"})
    wrong = {"business_id": first.scope["business_id"], "topic_id": first.scope["id"]}
    assert client.post(ack, params=wrong, json=receipt).status_code == 400
    assert other.command(identity)["state"] == "running"
    assert client.post(ack, params=command["scope"], json=receipt).status_code == 200
    assert other.command(identity)["state"] == "done"
    with first.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()

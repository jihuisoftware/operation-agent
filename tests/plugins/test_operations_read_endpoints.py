"""Opt-in browser reads are fenced at claim, handoff and receipt, including after restart."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import time

import pytest

from plugins.operations import login_status, workspace_broker
from plugins.operations.policy import DEFAULT
from plugins.operations.workspaces import Workspaces


def poll(store, worker="web", **options):
    return workspace_broker.poll(store.workspace, store.scope["account"], worker, False,
                                 read_protocol=2, **options)


def search(store):
    return store.enqueue("account", {"readonly_inventory": "xiaohongshu_collection",
                                     "operation": "search", "keyword": "咖啡", "limit": 2, "account_id": "me"})


def receipt(note="a" * 24):
    return {"account_id": "me", "ready": True,
            "urls": [f"https://www.xiaohongshu.com/search_result/{note}?xsec_token=private"],
            "observation": {"platform": "xiaohongshu", "intent": "content.search", "ids": [note]}}


@pytest.fixture
def topic(tmp_path):
    return configured(Workspaces(tmp_path))


def configured(directory):
    store = directory.store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="咖啡", goal="只读验证", account_id="me")
    policy["modules"]["research"] = True
    store.configure(policy, 0)
    workspace_broker.poll(directory, store.scope["account"], "web", True)
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": "logged_in", "account_id": "me"})
    return store


def test_only_one_worker_gets_the_read_and_receipt_is_bound_to_its_attempt(topic, tmp_path):
    key = search(topic)
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda name: poll(topic, name), ("web", "other")))
    [(owner, command)] = [(owner, reply["command"]) for owner, reply in zip(("web", "other"), replies)
                          if reply["command"]]
    assert command["id"] == key
    attempt = command["read_attempt"]
    assert attempt["generation"] == 1 and attempt["id"] and attempt["endpoint_id"]
    store = Workspaces(tmp_path).store()
    for invalid in (None, {}, {**attempt, "generation": True}, {**attempt, "id": "wrong"},
                    {**attempt, "generation": 0}, {**attempt, "endpoint_id": "other"}):
        with pytest.raises(ValueError):
            store.acknowledge(key, owner, receipt(), read_attempt=invalid)
    assert store.command(key)["state"] == "running"
    with pytest.raises(ValueError):
        store.acknowledge(key, owner, {**receipt(), "account_id": "other"}, read_attempt=attempt)
    assert store.command(key)["state"] == "running"
    store.acknowledge(key, owner, receipt(), read_attempt=attempt)
    store.acknowledge(key, owner, receipt(), read_attempt=attempt)
    with pytest.raises(ValueError):
        store.acknowledge(key, owner, receipt("b" * 24), read_attempt=attempt)
    assert store.command(key)["result"] == receipt()


@pytest.mark.parametrize("interruption", ["wake", "timeout", "takeover"])
def test_session_change_cannot_replay_into_the_next_lease(topic, interruption):
    old = search(topic)
    first = poll(topic)["command"]["read_attempt"]
    if interruption == "wake":
        assert not poll(topic, wake_only=True)["command"]
    elif interruption == "timeout":
        with topic.workspace.connection() as db:
            db.execute("UPDATE read_endpoints SET seen=0 WHERE worker='web'")
    else:
        with topic.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            workspace_broker.takeover(topic, db, "web", True)
            workspace_broker.takeover(topic, db, "web", False)
    current = poll(topic)["read_endpoint"]
    assert current["id"] == first["endpoint_id"] and current["generation"] > first["generation"]
    assert topic.command(old)["result"]["submitted"] is False
    next_command = search(topic)
    second = poll(topic)["command"]["read_attempt"]
    assert second["id"] != first["id"]
    with pytest.raises(ValueError):
        topic.acknowledge(old, "web", receipt(), read_attempt=first)
    with pytest.raises(ValueError):
        topic.acknowledge(next_command, "web", receipt(), read_attempt=first)
    with topic.connection() as db:
        assert db.execute("SELECT command_id FROM directory.account_leases").fetchone()[0] == next_command
    topic.acknowledge(next_command, "web", receipt(), read_attempt=second)


def test_legacy_worker_and_unrelated_commands_keep_the_old_wire_contract(topic):
    key = search(topic)
    reply = workspace_broker.poll(topic.workspace, topic.scope["account"], "old", False)
    assert "read_endpoint" not in reply and "read_attempt" not in reply["command"]
    topic.acknowledge(key, "old", receipt())
    probe = topic.enqueue("account", {})
    command = poll(topic)["command"]
    assert command["id"] == probe and "read_attempt" not in command
    topic.acknowledge(probe, "web", {"state": "logged_in", "account_id": "me"})


def test_an_unknown_protocol_never_downgrades_to_an_unfenced_claim(topic):
    key = search(topic)
    for version in (True, "2", 3):
        with pytest.raises(ValueError):
            workspace_broker.poll(topic.workspace, topic.scope["account"], "other", False, read_protocol=version)
    assert topic.command(key)["state"] == "queued"


def test_waiter_detects_a_disconnected_window_even_without_another_poll(topic):
    key = search(topic)
    poll(topic)
    with topic.workspace.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    outcome = topic.command(key)
    assert outcome["state"] == "done" and outcome["result"]["error_code"] == "READ_SESSION_ENDED"
    with topic.workspace.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()


@pytest.mark.parametrize("legacy", [True, False])
def test_replacement_window_frees_only_a_lost_login_read_then_rejects_the_old_receipt(topic, legacy, monkeypatch):
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    first = topic.enqueue("account", {})
    directory, account = topic.workspace, topic.scope["account"]
    old = workspace_broker.poll(directory, account, "lost", False, read_protocol=None if legacy else 2)
    assert old["command"]["id"] == first
    second = topic.enqueue("account", {})
    clock[0] += HEARTBEAT_SECONDS - 1
    assert not poll(topic, "new")["command"]
    assert topic.command(first)["state"] == "running"
    clock[0] += 2
    assert not workspace_broker.poll(directory, account, "recovering", True, wake_only=True, read_protocol=2)["command"]
    assert topic.command(first)["state"] == "running"
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda worker: poll(topic, worker), ("new", "other")))
    assert [r["command"]["id"] for r in replies if r["command"]] == [second]
    result = topic.command(first)["result"]
    assert result["error_code"] == "READ_SESSION_ENDED" and result["submitted"] is False
    with pytest.raises(ValueError):
        topic.acknowledge(first, "lost", {"state": "logged_in", "account_id": "other"})
    with directory.connection() as db:
        assert db.execute("SELECT command_id FROM account_leases").fetchone()[0] == second


def test_a_live_owner_keeps_its_login_read_when_another_window_would_be_ready(topic, monkeypatch):
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    key = topic.enqueue("account", {})
    assert poll(topic, "owner")["command"]["id"] == key
    for _ in range(3):
        clock[0] += HEARTBEAT_SECONDS - 1
        workspace_broker.poll(topic.workspace, topic.scope["account"], "owner", True, read_protocol=2)
        clock[0] += 2
        assert not poll(topic, "other")["command"]
        assert topic.command(key)["state"] == "running"


def test_unnegotiated_or_replaced_account_binding_cannot_retire_the_old_login_check(topic, monkeypatch):
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    key = topic.enqueue("account", {})
    assert poll(topic, "owner")["command"]["id"] == key
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)
    account = topic.scope["account"]
    workspace_broker.poll(topic.workspace, account, "legacy", True)
    assert topic.command(key)["state"] == "running"
    with topic.workspace.connection() as db:
        db.execute("UPDATE account_leases SET command_id='replacement' WHERE account_id=?", (account,))
    poll(topic, "new")
    assert topic.command(key)["state"] == "running"
    with topic.workspace.connection() as db:
        assert db.execute("SELECT command_id FROM account_leases").fetchone()[0] == "replacement"


def test_login_change_prevents_accepting_a_previously_claimed_observation(topic):
    key = search(topic)
    attempt = poll(topic)["command"]["read_attempt"]
    login_status.observe(topic, {"platform": "xiaohongshu", "worker": "web", "state": "verification"})
    with pytest.raises(ValueError):
        topic.acknowledge(key, "web", receipt(), read_attempt=attempt)
    assert topic.command(key)["result"]["error_code"] == "COLLECTION_CHANGED"


def test_a_negotiated_window_cannot_omit_the_protocol_to_claim_a_new_read(topic):
    poll(topic)
    key = search(topic)
    with pytest.raises(ValueError):
        workspace_broker.poll(topic.workspace, topic.scope["account"], "web", False)
    assert topic.command(key)["state"] == "queued"
    assert poll(topic)["command"]["read_attempt"]


def test_interruption_can_only_settle_a_read_as_unsubmitted(topic):
    from plugins.operations.sleep_receipts import accept

    key = search(topic)
    poll(topic)
    result = {"error_code": "SYSTEM_SUSPENDED", "power_epoch": "p", "error": "休眠中断"}
    body = {"id": key, "worker": "web"}
    with pytest.raises(ValueError):
        accept(topic, {**body, "result": {**result, "dispatch_state": "submission_started"}})
    assert topic.command(key)["state"] == "running"
    with topic.workspace.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=0")
    replay = {**body, "result": {**result, "dispatch_state": "read_only"}}
    assert accept(topic, replay)["ok"]
    assert accept(topic, replay)["ok"]
    assert topic.command(key)["result"]["submitted"] is False


def test_private_api_binds_poll_and_receipt_and_rejects_mixed_outcomes(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = "/api/plugins/operations"
        store = configured(Workspaces())
        key = search(store)
        options = {"account_id": store.scope["account"], "worker": "web", "read_protocol": 2}
        response = client.post(base + "/workspaces/worker/poll", json=options)
        assert response.status_code == 200, response.text
        command = response.json()["command"]
        assert command["id"] == key
        body = {"id": key, "worker": "web", "read_attempt": command["read_attempt"]}

        def ack(value):
            return client.post(base + "/worker/ack", params=command["scope"], json=value)

        assert ack({"id": key, "worker": "web", "result": receipt()}).status_code == 400
        for invalid in ({"account_id": "other", "error": "拒绝"}, {"submitted": True, "error": "失败"},
                        {"ready": False}, {"state": "published"}, {"error_code": "ACCOUNT_CHANGED"},
                        {"urls": []}, {"state": "blocked", "submitted": False, "error": "错误"}):
            assert ack({**body, "result": {**receipt(), **invalid}}).status_code == 400
        assert store.command(key)["state"] == "running"
        assert ack({**body, "result": receipt()}).status_code == 200
        assert ack({**body, "result": receipt()}).status_code == 200
        assert store.command(key)["result"] == receipt()


@pytest.mark.parametrize("unavailable", [False, True])
def test_detail_receipt_is_bound_to_the_requested_note_and_cannot_mix_outcomes(topic, unavailable):
    url = receipt()["urls"][0]
    key = topic.enqueue("account", {"readonly_inventory": "xiaohongshu_collection",
                                    "operation": "read", "url": url, "account_id": "me"})
    attempt = poll(topic)["command"]["read_attempt"]
    content = {"ready": True, "title": "手冲", "text": "笔记正文", "account_id": "me",
               "url": "https://www.xiaohongshu.com/explore/" + "a" * 24}
    missing = {"state": "unavailable", "account_id": "me", "code": "NOTE_UNAVAILABLE", "reason": "无法访问"}
    for invalid in ({**content, "url": receipt("b" * 24)["urls"][0]}, {**missing, "text": "旧正文"}):
        with pytest.raises(ValueError):
            topic.acknowledge(key, "web", invalid, read_attempt=attempt)
    expected = missing if unavailable else content
    topic.acknowledge(key, "web", expected, read_attempt=attempt)
    assert topic.command(key)["result"] == expected


def test_late_sleep_journal_does_not_reopen_an_expired_read(topic):
    from plugins.operations.sleep_receipts import accept

    key = search(topic)
    poll(topic)
    with topic.connection() as db:
        db.execute("UPDATE commands SET expires=expires-3600 WHERE id=?", (key,))
    expired = topic.command(key)
    assert expired["state"] == "interrupted"
    result = {"error_code": "SYSTEM_SUSPENDED", "power_epoch": "p", "error": "休眠中断",
              "dispatch_state": "read_only"}
    assert accept(topic, {"id": key, "worker": "web", "result": result})["ok"]
    assert topic.command(key) == expired

"""Ending a lost preparation never reissues a command or consumes a submission permit."""
import time

import pytest
from starlette.testclient import TestClient

from plugins.operations import action_details, workspace_broker
from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins import test_operations_comment_receipts as comments

topic = writes.topic
claimed = comments.claimed


def replacement(store, monkeypatch):
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)
    reply = workspace_broker.poll(store.workspace, store.scope["account"], "replacement", True,
                                  read_protocol=2, write_protocol=1)
    assert reply["write_block"] and not reply["command"]


def request(store, action, command, monkeypatch):
    from hermes_cli import web_server

    path = "/api/plugins/operations/actions/" + action
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def detail():
            response = client.get(path + "/detail", params=scope)
            assert response.status_code == 200, response.text
            return response.json()

        def stop(body):
            return client.post(path + "/stop-preparation", params=scope, json=body)

        assert not detail().get("lost_window")
        replacement(store, monkeypatch)
        lost = detail()["lost_window"]
        assert set(lost) == {"fence", "review"}
        assert lost["fence"] == command["write_attempt"]["fence"] and len(lost["review"]) == 64
        body = {"review": lost["review"]}
        for wrong in ({}, {"review": "wrong"}, {**body, "force": True}):
            assert stop(wrong).status_code == 400
        assert store.command(command["id"])["state"] == "running"
        assert stop(body).status_code == 200
        assert stop(body).status_code == 400
        final = detail()
        assert final["state"] == "blocked" and not final.get("lost_window")
        assert "提交前" in final["issue"]["title"]
        assert not final["write_attempts"][0]["permits"]
        assert final["write_attempts"][0]["operator_stopped"] is True
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases UNION ALL SELECT 1 FROM directory.principal_leases").fetchone()
        assert not db.execute("SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM operator.submissions").fetchone()
        assert db.execute("SELECT state FROM directory.account_actions WHERE action_id=?", (action,)).fetchone()[0] == "blocked"
        assert db.execute("SELECT count(*) FROM commands WHERE action_id=?", (action,)).fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM events WHERE kind='preparation_stopped'").fetchone()[0] == 1
    assert not writes.poll(store, "replacement")["command"]
    assert not store.command(command["id"])["result"]["submitted"]


def test_operator_stops_only_the_unarmed_publish(topic, monkeypatch):
    command = writes.poll(topic)["command"]
    request(topic, topic.command(command["id"])["action_id"], command, monkeypatch)
    with pytest.raises(ValueError):
        writes.grant(topic, command)
    with pytest.raises(ValueError):
        topic.acknowledge(command["id"], "web", {"state": "submitted"}, write_attempt=command["write_attempt"])


def test_another_topic_can_locate_a_lost_publication_but_must_return_to_the_original_to_stop_it(topic, monkeypatch):
    from plugins.operations.dashboard.workspace_api import selection
    from plugins.operations.execution import lost_window

    directory = topic.workspace
    original = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]}
    sibling = directory.create("其他主题", business=original["business_id"])
    selection(sibling)
    command = writes.poll(topic)["command"]
    action = topic.command(command["id"])["action_id"]
    replacement(topic, monkeypatch)
    account = topic.scope["account"]
    for _ in range(2):
        reply = workspace_broker.poll(directory, account, "replacement", True, read_protocol=2, write_protocol=1)
        assert reply["write_owner"] == {"scope": original, "kind": "publish", "action_id": action,
                                        "epoch": topic.scope["run_epoch"]}
        assert reply["write_block"] and not reply["command"]
    assert not action_details.detail(topic, action)["lost_window"]["review"]
    assert "write_owner" not in workspace_broker.poll(directory, account, "legacy", True)
    assert "write_owner" not in workspace_broker.poll(directory, account, "wake", True, wake_only=True,
                                                       read_protocol=2, write_protocol=1)
    selection(original)
    review = action_details.detail(topic, action)["lost_window"]["review"]
    assert review and lost_window.stop(topic, action, {"review": review})
    freed = writes.poll(topic, "replacement")
    assert not freed["write_block"] and "write_owner" not in freed


def test_write_reference_is_only_for_the_current_lease_and_never_contains_comment_text(claimed):
    store, identity, command = claimed
    assert "write_owner" not in writes.poll(store)
    seen = writes.poll(store, "other")
    assert seen["write_owner"] == {"scope": command["scope"], "kind": "comment", "action_id": identity,
                                   "epoch": store.scope["run_epoch"]}
    with store.workspace.connection() as db:
        db.execute("UPDATE account_leases SET command_id='replaced'")
    stale = writes.poll(store, "other")
    assert stale["write_block"] and "write_owner" not in stale


def test_busy_account_check_has_no_action_link(topic):
    from plugins.operations import service

    with topic.connection() as db:
        action = db.execute("SELECT id FROM actions WHERE state='queued'").fetchone()[0]
    service.cancel_action(topic, action)
    key = topic.enqueue("account", {})
    assert writes.poll(topic)["command"]["id"] == key
    other = writes.poll(topic, "other")
    assert other["write_block"] and "write_owner" not in other


def test_older_stop_history_cannot_hide_a_later_interruption(topic, monkeypatch):
    from plugins.operations.execution import lost_window

    command = writes.poll(topic)["command"]
    action = topic.command(command["id"])["action_id"]
    replacement(topic, monkeypatch)
    review = action_details.detail(topic, action)["lost_window"]["review"]
    lost_window.stop(topic, action, {"review": review})
    # Another preparation may be interrupted while queued, with no new write attempt.
    with topic.connection() as db:
        db.execute("""INSERT INTO commands SELECT 'later',action_id,kind,payload,'queued',NULL,0,'{}'
                      FROM commands WHERE id=?""", (command["id"],))
        db.execute("UPDATE actions SET state='queued',result='{}' WHERE id=?", (action,))
    assert topic.command("later")["state"] == "interrupted"
    current = action_details.detail(topic, action)
    assert current["write_attempts"][0]["operator_stopped"]
    assert "本次未执行" in current["issue"]["title"]


def test_worker_error_code_is_not_an_operator_stop(topic):
    command = writes.poll(topic)["command"]
    writes.grant(topic, command)
    topic.acknowledge(command["id"], "web", {"state": "blocked", "error_code": "STOPPED_BEFORE_PERMIT",
                      "submitted": False}, write_attempt=command["write_attempt"])
    detail = action_details.detail(topic, topic.command(command["id"])["action_id"])
    assert detail["state"] == "unknown" and not detail["can_retry"]
    assert detail["issue"]["kind"] != "not_executed"
    assert not detail["write_attempts"][0].get("operator_stopped")


def test_operator_stops_only_the_unarmed_comment(claimed, monkeypatch):
    store, action, command = claimed
    request(store, action, command, monkeypatch)
    with pytest.raises(ValueError):
        writes.grant(store, command, comment_baseline=comments.BASELINE)
    with pytest.raises(ValueError):
        comments.ack(store, command, comments.PROOF)


@pytest.mark.parametrize("granted", [False, True])
def test_legacy_commands_remain_held_even_without_a_permit(topic, monkeypatch, granted):
    command = topic.claim("web")
    assert "write_attempt" not in command
    if granted:
        with topic.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            writes.permit_submit(topic, db, command["id"], "web", topic.scope["run_epoch"])
    replacement(topic, monkeypatch)
    detail = action_details.detail(topic, topic.command(command["id"])["action_id"])
    assert detail["lost_window"]["review"] is None
    assert topic.command(command["id"])["state"] == "running"


@pytest.mark.parametrize("changed", ["permit", "reconnected", "prior-runtime", "principal", "evidence", "result", "receipt"])
def test_operator_cannot_end_a_changed_or_armed_attempt(topic, monkeypatch, changed):
    command = writes.poll(topic)["command"]
    action = topic.command(command["id"])["action_id"]
    if changed == "permit":
        writes.grant(topic, command)
    replacement(topic, monkeypatch)
    offer = action_details.detail(topic, action)["lost_window"]
    from plugins.operations.execution import lost_window

    if changed == "permit":
        assert offer["review"] is None
    elif changed == "reconnected":
        writes.poll(topic)
    else:
        cases = {
            "prior-runtime": ("INSERT INTO operator.submissions VALUES (?,?,?)",
                              (command["id"], topic.scope["run_epoch"], command["expires"])),
            "principal": ("UPDATE directory.principal_leases SET command_id='other'", ()),
            "result": ("UPDATE commands SET result=json_object('state','submitted') WHERE id=?", (command["id"],)),
            "receipt": ("INSERT INTO write_receipts VALUES (?, 'old', 'unknown', ?)",
                        (command["write_attempt"]["id"], time.time())),
            "evidence": ("INSERT INTO objects VALUES (?, 'browser_step', json_object('command_id',?,"
                         "'name','submit','phase','started'), '2026-12-22')", ("step", command["id"])),
        }
        with topic.connection() as db:
            db.execute(*cases[changed])
    with pytest.raises(ValueError):
        lost_window.stop(topic, action, {"review": offer["review"]})
    assert topic.command(command["id"])["state"] == "running"
    assert not (action_details.detail(topic, action).get("lost_window") or {}).get("review")


def test_disconnected_offer_cannot_be_used_after_topic_switch_or_replayed_concurrently(topic, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from plugins.operations.dashboard.workspace_api import selection
    from plugins.operations.execution import lost_window

    command = writes.poll(topic)["command"]
    action = topic.command(command["id"])["action_id"]
    replacement(topic, monkeypatch)
    first = action_details.detail(topic, action)["lost_window"]["review"]
    sibling = topic.workspace.create("备用主题", business=topic.scope["business_id"])
    selection(sibling)
    assert not action_details.detail(topic, action)["lost_window"]["review"]
    selection({"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]})
    with pytest.raises(ValueError):
        lost_window.stop(topic, action, {"review": first})
    current = action_details.detail(topic, action)["lost_window"]["review"]
    assert current and current != first

    def confirm(_):
        try:
            return lost_window.stop(topic, action, {"review": current})
        except ValueError as error:
            assert str(error) == lost_window.STALE
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm, range(2))) == [False, True]
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM events WHERE kind='preparation_stopped'").fetchone()[0] == 1

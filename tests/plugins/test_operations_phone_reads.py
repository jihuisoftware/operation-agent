"""A quick hand-back cannot carry an earlier reading request into a later session."""
import json

import pytest

from plugins.operations import direct_messages, messages, phone_control, review_queue
from plugins.operations.business_run import permit_submit
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins import test_operations_operator_acceptance as operator
from tests.plugins.test_operations_phone_control import request
from tests.plugins.test_operations_read_endpoints import configured, poll, search, receipt

topic = writes.topic
shop = operator.shop


def hand_back(store):
    body = request(store)
    assert phone_control.control(store.workspace, body)["state"] == "held"
    assert phone_control.control(store.workspace, {"action": "release", "id": body["id"]})["state"] == "released"


@pytest.mark.parametrize(("kind", "payload"), [
    ("inbox", {"kind": "dm", "operator_dm": "receive"}),
    ("inbox", {"kind": "reply"}),
    ("inbox", {"kind": "comment"}),
    ("account", {"readonly_inventory": "zhihu_notifications"}),
    ("account", {"readonly_inventory": "notifications"}),
    ("account", {"readonly_inventory": "weibo_notifications"}),
    ("account", {"readonly_inventory": "comment"}),
])
def test_private_and_public_queue_entries_do_not_survive_a_quick_handover(tmp_path, kind, payload):
    store = configured(Workspaces(tmp_path))
    key = store.enqueue(kind, {**payload, "account_id": "me"})
    probe = store.enqueue("account", {"account_id": "me"})
    hand_back(store)
    reopened = Workspaces(tmp_path).store()
    assert not poll(reopened)["command"]
    old = reopened.command(key)
    assert old["result"]["error_code"] == "PHONE_TAKEOVER"
    assert not old["worker"] and old["result"]["dispatch_state"] == "not_started"
    login = poll(reopened)["command"]
    assert login["id"] == probe and login["intent"] == "account.check"
    reopened.acknowledge(probe, "web", {"state": "logged_in", "account_id": "me"})
    fresh = reopened.enqueue(kind, {**payload, "account_id": "me"})
    assert poll(reopened)["command"]["id"] == fresh


def test_only_a_new_content_request_can_issue_a_read_attempt(tmp_path):
    store = configured(Workspaces(tmp_path))
    first = search(store)
    hand_back(store)
    assert not poll(store)["command"]
    assert store.command(first)["result"]["error_code"] == "PHONE_TAKEOVER"
    next_key = search(store)
    fresh = poll(store)["command"]
    assert fresh["id"] == next_key
    store.acknowledge(next_key, "web", receipt(), read_attempt=fresh["read_attempt"])
    assert store.command(next_key)["result"]["ready"]


def submitted(store):
    command = writes.poll(store)["command"]
    writes.grant(store, command)
    store.acknowledge(command["id"], "web", {**writes.REFERENCE, "state": "submitted", "submitted": True},
                      write_attempt=command["write_attempt"])
    return store.command(command["id"])["action_id"]


@pytest.mark.parametrize("next_step", ["poll", "expire", "manual"])
def test_old_readback_cannot_create_page_evidence_or_consume_the_next_gesture(topic, next_step):
    identity = submitted(topic)
    with topic.connection() as db:
        previous = db.execute("SELECT result FROM actions WHERE id=?", (identity,)).fetchone()[0]
        key = review_queue.load(db, identity)["command_id"]
    hand_back(topic)
    if next_step == "expire":
        with topic.connection() as db:
            db.execute("UPDATE commands SET expires=0 WHERE id=?", (key,))
        topic.command(key)
    elif next_step == "poll":
        assert not writes.poll(topic)["command"]
    if next_step != "manual":
        with topic.connection() as db:
            tracking = review_queue.load(db, identity)
            assert tracking["state"] == "needs_attention" and tracking["attempts"] == 0
    fresh = review_queue.request_check(topic, identity)["command_id"]
    assert fresh and fresh != key
    assert topic.command(key)["result"]["error_code"] == "PHONE_TAKEOVER"
    command = writes.poll(topic)["command"]
    assert command["id"] == fresh and command["kind"] == "verify" and "write_attempt" not in command
    with topic.connection() as db:
        state, result = db.execute("SELECT state,result FROM actions WHERE id=?", (identity,)).fetchone()
        assert state == "submitted" and json.loads(result) == json.loads(previous)
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1


def test_no_verification_can_be_authorized_during_the_hold(topic):
    identity = submitted(topic)
    pause = request(topic)
    assert phone_control.control(topic.workspace, pause)["state"] == "held"
    with pytest.raises(ValueError, match="手机"):
        review_queue.request_check(topic, identity)
    assert phone_control.control(topic.workspace, {"action": "release", "id": pause["id"]})["state"] == "released"
    assert not writes.poll(topic)["command"]


def test_takeover_drain_keeps_a_real_receipt_without_opening_a_browser_check(topic):
    command = writes.poll(topic)["command"]
    writes.grant(topic, command)
    pause = request(topic)
    assert phone_control.control(topic.workspace, pause)["state"] == "waiting"
    topic.acknowledge(command["id"], "web", {**writes.REFERENCE, "state": "submitted", "submitted": True},
                      write_attempt=command["write_attempt"])
    identity = topic.command(command["id"])["action_id"]
    with topic.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id=?", (identity,)).fetchone()[0] == "submitted"
        assert not db.execute("SELECT 1 FROM commands WHERE kind='verify'").fetchone()
    assert phone_control.control(topic.workspace, {"action": "release", "id": pause["id"]})["state"] == "released"
    key = review_queue.request_check(topic, identity)["command_id"]
    assert writes.poll(topic)["command"]["id"] == key


def test_private_readback_needs_a_fresh_operator_gesture(shop):
    from plugins.operations.workspace_execution import observe_account

    observe_account(shop, dict(worker="sim", platform="xiaohongshu", state="logged_in", account_id="me"))
    item = dict(id="incoming", text="能带狗吗", thread_id="thread", inbound=True, direction="incoming")
    messages.read_items(shop, "dm", "me", [item], auto=False, day=local_day(shop.policy()[1]))
    inbox = direct_messages.inbox(shop)
    body = {**inbox, **inbox["items"][0], "knowledge": 0, "text": "可以呀 坐露台就行"}
    sent = direct_messages.send(shop, body)
    command = shop.claim("sim")
    with shop.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(shop, db, command["id"], "sim", shop.scope["run_epoch"])
    shop.acknowledge(command["id"], "sim", {"state": "unknown", "submitted": True})
    check = {**body, **direct_messages.inbox(shop)["items"][0], **sent, "operation": "verify"}
    first = direct_messages.reconcile(shop, check)["command_id"]
    hand_back(shop)
    assert shop.claim("sim") is None
    assert shop.command(first)["result"]["error_code"] == "PHONE_TAKEOVER"
    assert shop.claim("sim") is None
    row = direct_messages.inbox(shop)["items"][0]
    assert row["state"] == "verify"
    fresh = direct_messages.reconcile(shop, {**check, **row})["command_id"]
    assert fresh != first
    actual = shop.claim("sim")
    assert actual["id"] == fresh and actual["payload"]["operator_dm"] == "verify"
    assert "write_attempt" not in actual

"""Follow the embedded login without configuring an account or trusting cached evidence."""
from copy import deepcopy
import json

import pytest

from plugins.operations import blueprints, workflow
from plugins.operations.policy import DEFAULT
from plugins.operations.store import Store


def test_current_login_is_resolved_per_stage_and_recorded_without_changing_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    policy = deepcopy(DEFAULT)
    policy.update(topic="路线", goal="回答开放时间", knowledge=["每天九点开放"])
    policy["modules"]["comments"] = True
    body = {"version": 0, "policy": policy, "mode": "enable", "request_id": "auto-account"}
    assert blueprints.preview(store, body)["missing"] == {}
    blueprints.apply(store, body)
    version, policy = store.policy()
    monkeypatch.setattr(workflow, "generate", lambda *args, **kwargs: {
        "actions": [{"id": "message", "text": "每天九点开放", "knowledge_ids": [0]}]})
    active = {"account": "first"}
    original = store.command
    commands = []

    def consume(identity):
        command = store.claim("desktop")
        assert command["id"] == identity
        commands.append(command)
        if command["kind"] == "account":
            result = {"account_id": active["account"]}
        elif command["payload"].get("read_comment"):
            result = {"target": "message", "ready": True, "body": "开放时间？", "account_id": active["account"]}
        elif command["kind"] == "inbox":
            assert command["payload"]["account_id"] == active["account"]
            result = {"items": [{"id": "message", "text": "开放时间？"}]}
        else:
            assert command["payload"]["account_id"] == active["account"]
            result = {"state": "confirmed", "evidence": "模拟消息回执"}
        store.acknowledge(identity, "desktop", result)
        return original(identity)

    monkeypatch.setattr(store, "command", consume)
    for account in ("first", "first", "second"):
        active["account"] = account
        workflow.interact(store, policy, "2026-10-31", version, kinds=("comment",))
    actions = store.snapshot()["actions"]
    assert {json.loads(a["data"])["account_id"] for a in actions} == {"first", "second"}
    assert len(actions) == 2
    assert {item["account_id"] for item in store.objects("inbox")} == {"first", "second"}
    assert sum(c["kind"] == "account" for c in commands) == 3
    assert store.policy() == (version, policy)
    assert policy["account_id"] == ""


def test_missing_live_identity_cannot_reserve_or_send_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="路线", goal="回复评论")
    policy["modules"]["dm"] = True
    store.configure(policy, 0)
    monkeypatch.setattr(workflow, "browser", lambda *args, **kwargs: {"account_id": ""})
    with pytest.raises(ValueError, match="扫码登录"):
        workflow.interact(store, policy, "2026-10-31", 1, kinds=("reply",))
    with pytest.raises(ValueError, match="识别"):
        store.reserve_action({"kind": "reply", "account_id": "", "target": "message"}, 1)
    assert not store.snapshot()["actions"]


@pytest.mark.parametrize("manual", [False, True])
def test_repeated_action_deduplicates_in_its_account_and_batch(tmp_path, monkeypatch, manual):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="路线", goal="回复评论")
    policy["modules"]["dm"] = True
    store.configure(policy, 0)
    store.manual_run_id = "batch" if manual else None
    action = {"kind": "reply", "account_id": "first", "target": "message"}
    identity = store.reserve_action(action, 1)
    with store.connection() as db:
        db.execute("UPDATE actions SET state='confirmed' WHERE id=?", (identity,))
    assert store.reserve_action(action, 1) is None
    assert store.reserve_action({**action, "account_id": "second"}, 1)
    assert {a["id"] for a in store.snapshot()["actions"]} >= {identity}
    assert len(store.snapshot()["actions"]) == 2


def test_notification_approval_does_not_follow_a_login_change(tmp_path, monkeypatch):
    from plugins.operations import login_status, message_review, messages, notification_intake
    from plugins.operations.policy import local_day
    from plugins.operations.workspaces import Workspaces

    store = Workspaces(tmp_path).store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="路线", goal="评论答疑", receive_reactions=False)
    policy["modules"]["dm"] = True
    version = store.configure(policy,version)
    day = local_day(policy)
    active = {"account": "one"}

    def inbox(owner,kind,payload):
        assert kind=="inbox" and payload["account_id"]==active["account"]
        return {"account_id":active["account"],"notification_source":"reply",
                "items":[{"id":"same-id","text":"几点开放"}]}

    monkeypatch.setattr(notification_intake,"browser",inbox)
    monkeypatch.setattr(workflow,"generate",lambda *_:{"actions":["reply"],"reply":"九点开放","reason":"已核对"})
    for account in ("one","two"):
        active["account"]=account
        store.claim("sim",busy=True)
        login_status.observe(store,{"worker":"sim","platform":"xiaohongshu","state":"logged_in","account_id":account})
        monkeypatch.setattr(notification_intake,"resolve_account",lambda *_:active["account"])
        workflow.interact(store,policy,day,version,kinds=("dm",))
        row,=messages.listing(store,account_view=True)["items"]
        assert row["account"]==account and row["state"]=="review_pending"
        assert store.claim("sim") is None
        message_review.decide(store,row["id"],{"operation":"approve","revision":row["revision"]})
    message_review.execute_approved_notifications(store,policy,day,version)
    command=store.claim("sim")
    assert command["kind"]=="message_review" and command["payload"]["account_id"]=="two"
    assert messages.listing(store)["total"]==2
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0]==1

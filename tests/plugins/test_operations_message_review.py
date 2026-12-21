"""Notification plans require an exact operator decision and per-action evidence."""

import pytest

from plugins.operations import messages, message_review
from plugins.operations.store import Store


def prepare(tmp_path, monkeypatch, kind, actions, *, store=None):
    store = store or Store(tmp_path / "topic.db")
    version, policy = store.policy()
    policy.update(topic="答疑", enabled=True, paused=False, goal="回答问题")
    policy["modules"].update(dm=True, follow=True)
    store.configure(policy, version)
    messages.read_items(
        store,
        kind,
        "me",
        [{"id": "incoming", "text": "问题", "follows_me": True}],
        auto=False,
        day="2026-11-30",
    )
    (row,) = messages.listing(store)["items"]
    monkeypatch.setattr(
        "plugins.operations.workflow.generate",
        lambda *a: {
            "actions": actions,
            "reply": "答复" if "reply" in actions else "",
            "reason": "建议",
        },
    )
    return store, row["id"]


def decide(store, ident, op):
    revision = messages.detail(store, ident)["revision"]
    return message_review.decide(store, ident, {"operation": op, "revision": revision})


def test_phone_control_returns_a_stale_unstarted_review_to_the_operator(tmp_path, monkeypatch):
    from uuid import uuid4
    from plugins.operations.phone_control import control
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like"], store=directory.store())
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    scope = store.scope
    token = str(uuid4())
    control(directory, dict(action="pause", id=token, business=scope["business_id"], topic=scope["id"],
                            account=scope["account"], epoch=scope["run_epoch"]))
    control(directory, {"action": "release", "id": token})
    assert store.claim("viewer") is None
    view = messages.detail(store, ident)
    assert view["state"] == "review_verify" and view["phone_recheck"] and not view["can_retry"]


@pytest.mark.parametrize("checking", [True, False])
def test_disconnect_only_releases_notification_verification_and_never_replays_a_step(tmp_path, monkeypatch, checking):
    import time
    from plugins.operations import login_status, workspace_broker
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=directory.store())
    store.claim("viewer", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="me", worker="viewer"))
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    command = store.claim("viewer")
    if checking:
        store.acknowledge(command["id"], "viewer", {"state": "unknown", "verified": {"reply": "回复成功"}})
        decide(store, ident, "verify_review")
        command = store.claim("viewer")
    assert command["payload"]["verify_only"] is checking
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)
    reply = workspace_broker.poll(directory, store.scope["account"], "replacement", False,
                                  read_protocol=2, write_protocol=1)
    assert not reply["command"]
    current = messages.detail(store, ident)
    assert not current["can_retry"]
    if not checking:
        assert reply["write_block"] and store.command(command["id"])["state"] == "running"
        return
    assert not reply["write_block"] and current["state"] == "review_verify"
    assert current["history"][-1]["evidence"] == {"reply": "回复成功"}
    assert "断开" in current["reason"]
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    decide(store, ident, "verify_review")
    next_check = store.claim("replacement")
    assert next_check["payload"]["verify_only"] and next_check["id"] != command["id"]
    assert next_check["payload"]["previously_verified"] == {"reply": "回复成功"}
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


def test_locate_approved_notification_and_follow_only_the_unconfirmed_step(tmp_path, monkeypatch):
    from plugins.operations import login_status, workspace_broker
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=directory.store())
    store.claim("desktop", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="me", worker="desktop"))
    account = store.scope["account"]

    def poll(worker):
        return workspace_broker.poll(directory, account, worker, False, read_protocol=2, write_protocol=1)

    def progress():
        return messages.detail(store, ident)["review_steps"]

    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    assert progress() == {"like": "queued", "reply": "queued"}
    command = poll("desktop")["command"]
    attempt = command["write_attempt"]
    other = poll("watcher")
    assert other["write_owner"] == {"scope": command["scope"], "message_id": ident,
                                    "kind": "notification", "epoch": store.scope["run_epoch"]}
    assert not other["command"] and other["write_block"]
    assert progress() == {"like": "preparing", "reply": "preparing"}
    for step in ("like", "reply"):
        message_review.check_execution(store, command["id"], "desktop", submitting=True,
                                       step=step, write_attempt=attempt)
        if step == "like":
            assert progress() == {"like": "permitted", "reply": "preparing"}
    assert progress() == {"like": "permitted", "reply": "permitted"}
    store.acknowledge(command["id"], "desktop", {"state": "unknown", "verified": {"like": "合成点赞证据"}},
                      write_attempt=attempt)
    assert "write_owner" not in poll("watcher")
    assert progress() == {"like": "confirmed", "reply": "pending"}
    assert not messages.detail(store, ident)["can_retry"]
    decide(store, ident, "verify_review")
    read = poll("desktop")["command"]
    assert read["payload"]["verify_only"] is True and "write_attempt" not in read
    assert "write_owner" not in poll("watcher")
    assert progress() == {"like": "confirmed", "reply": "checking"}
    store.acknowledge(read["id"], "desktop", {"state": "confirmed", "verified": {"reply": "合成核对证据"}})
    assert progress() == {"like": "confirmed", "reply": "confirmed"}
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


def test_each_approved_step_gets_one_non_interchangeable_write_grant(tmp_path, monkeypatch):
    from plugins.operations import login_status, workspace_broker
    from plugins.operations.business_run import permit_submit
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=directory.store())
    store.claim("desktop", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="me", worker="desktop"))
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    response = workspace_broker.poll(directory, store.scope["account"], "desktop", False,
                                     read_protocol=2, write_protocol=1)
    command = response["command"]
    attempt = command["write_attempt"]

    def consume(step):
        return message_review.check_execution(store, command["id"], "desktop", submitting=True,
                                              step=step, write_attempt=attempt)["permit"]

    with store.connection() as db, pytest.raises(ValueError):
        permit_submit(store, db, command["id"], "desktop", store.scope["run_epoch"], write_attempt=attempt)
    for step in (None, "follow", "publish.post"):
        with pytest.raises(ValueError):
            consume(step)
    first = consume("like")
    with pytest.raises(ValueError):
        consume("like")
    second = consume("reply")
    assert first["id"] != second["id"]
    assert second["fence"] == first["fence"] == attempt["fence"]


def test_notification_reference_tracks_the_same_worker_as_the_principal_lease(tmp_path, monkeypatch):
    from plugins.operations import login_status
    from plugins.operations.workspaces import Workspaces
    from tests.plugins.test_operations_write_attempts import poll

    store, ident = prepare(tmp_path, monkeypatch, "follow", ["follow"], store=Workspaces(tmp_path).store())
    store.claim("web", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="me", worker="web"))
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    assert poll(store)["command"]["intent"] == "message.apply"
    assert poll(store, "other")["write_owner"]["message_id"] == ident
    with store.connection() as db:
        db.execute("UPDATE directory.principal_leases SET worker='replacement'")
    assert "write_owner" not in poll(store, "other")


@pytest.mark.parametrize(
    "kind,actions",
    [
        ("reply", []),
        ("follow", []),
        ("follow", ["follow"]),
        ("reply", ["reply"]),
        ("reply", ["like"]),
        ("reply", ["like", "reply"]),
    ],
)
def test_review_lifecycle(tmp_path, monkeypatch, kind, actions):
    store, ident = prepare(tmp_path, monkeypatch, kind, actions)
    assert messages.detail(store, ident)["flow_state"] == "generate"
    decide(store, ident, "generate")
    assert messages.listing(store, state="flow_review")["total"] == 1
    assert store.claim("worker") is None
    decide(store, ident, "reject")
    assert messages.detail(store, ident)["flow_state"] == "generate"
    decide(store, ident, "generate")
    rev = messages.detail(store, ident)["revision"]
    version, policy = store.policy()
    policy["goal"] = "更新后的运营目标"
    approval_version = store.configure(policy, version)
    decide(store, ident, "approve")
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"revision": rev, "operation": "approve"})
    if actions:
        assert messages.detail(store, ident)["flow_state"] == "execute"
        assert store.claim("worker") is None
        decide(store, ident, "execute")
        cmd = store.claim("worker")
        assert (
            cmd["kind"] == "message_review"
            and cmd["payload"]["proposal"]["actions"] == actions
        )
        assert cmd["payload"]["policy_version"] == approval_version
        assert cmd["payload"]["proposal"]["reply"] == ("答复" if "reply" in actions else "")
        assert messages.detail(store, ident)["state"] == "review_queued"
        message_review.check_execution(store, cmd["id"], "worker", submitting=True)
        assert messages.listing(store, state="flow_executing")["total"] == 1
        assert messages.listing(store, state="flow_verify")["total"] == 0
        store.acknowledge(
            cmd["id"],
            "worker",
            {"state": "confirmed", "verified": {a: "回执" for a in actions[:-1]}},
        )
        assert messages.detail(store, ident)["flow_state"] == "verify"
        decide(store, ident, "verify_review")
        cmd = store.claim("worker")
        assert cmd["payload"]["verify_only"]
        store.acknowledge(
            cmd["id"],
            "worker",
            {"state": "confirmed", "verified": {a: "已核实" for a in actions}},
        )
    assert messages.listing(store, state="flow_done")["total"] == 1


def test_reactions_are_informational(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reaction", [])
    assert messages.detail(store, ident)["flow_state"] is None
    assert messages.listing(store, state="flow_generate")["total"] == 0
    with pytest.raises(ValueError):
        decide(store, ident, "generate")


def test_old_follow_plan_can_wait_until_follow_is_enabled_again(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "follow", ["follow"])
    decide(store, ident, "generate")
    version, policy = store.policy()
    policy["modules"]["follow"] = False
    version = store.configure(policy, version)
    decide(store, ident, "approve")
    with pytest.raises(ValueError, match="模块"):
        decide(store, ident, "execute")
    assert store.claim("worker") is None
    policy["modules"]["follow"] = True
    store.configure(policy, version)
    decide(store, ident, "execute")
    assert store.claim("worker")["payload"]["proposal"]["actions"] == ["follow"]


def test_manual_retry_preserves_verified_actions_and_prevents_overlapping_commands(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"])
    decide(store, ident, "generate")
    decide(store, ident, "approve")
    decide(store, ident, "execute")
    first = store.claim("worker")
    message_review.check_execution(store, first["id"], "worker", submitting=True)
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    store.acknowledge(first["id"], "worker", {"state": "unknown", "verified": {"reply": "回复成功"}})
    assert not messages.detail(store, ident)["can_retry"]
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    decide(store, ident, "verify_review")
    check = store.claim("worker")
    store.acknowledge(check["id"], "worker", {"state": "unknown", "error": "网页超时"})
    assert not messages.detail(store, ident)["can_retry"]
    decide(store, ident, "verify_review")
    check = store.claim("worker")
    store.acknowledge(check["id"], "worker", {"state": "failed", "not_applied": ["like"]})
    assert messages.detail(store, ident)["can_retry"]
    decide(store, ident, "retry_review")
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    interrupted = store.claim("worker")
    store.acknowledge(interrupted["id"], "worker", {"state": "failed", "submitted": False, "dispatch_state": "read_only"})
    assert messages.detail(store, ident)["flow_state"] == "execute"
    decide(store, ident, "execute")
    unliked = store.claim("worker")
    store.acknowledge(unliked["id"], "worker", {"state": "failed", "not_applied": ["like"], "submitted": True})
    assert messages.detail(store, ident)["flow_state"] == "verify"
    decide(store, ident, "verify_review")
    uncertain_check = store.claim("worker")
    store.acknowledge(uncertain_check["id"], "worker", {"state": "unknown", "submitted": True})
    decide(store, ident, "verify_review")
    retry_probe = store.claim("worker")
    store.acknowledge(retry_probe["id"], "worker", {"state": "failed", "not_applied": ["like"]})
    assert messages.detail(store, ident)["can_retry"]
    decide(store, ident, "retry_review")
    uncertain = store.claim("worker")
    store.acknowledge(uncertain["id"], "worker", {"state": "unknown", "submitted": True})
    assert not messages.detail(store, ident)["can_retry"]
    decide(store, ident, "verify_review")
    check = store.claim("worker")
    store.acknowledge(check["id"], "worker", {"state": "failed", "not_applied": ["like"]})
    decide(store, ident, "retry_review")
    retry = store.claim("worker")
    assert retry["payload"]["proposal"] == first["payload"]["proposal"]
    assert retry["payload"]["verify_only"] is False
    assert retry["payload"]["previously_verified"] == {"reply": "回复成功"}
    store.acknowledge(retry["id"], "worker", {"state": "confirmed", "verified": {"like": "已赞"}})
    assert messages.detail(store, ident)["flow_state"] == "done"

@pytest.mark.parametrize("logged_in", [True, False])
def test_explicit_verify_checks_account_after_a_previous_browser_block(tmp_path, monkeypatch, logged_in):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from plugins.operations import execution_pause, workflow
    from plugins.operations.dashboard.message_api import router
    from plugins.operations.workspace_execution import observe_account

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like"], store=Store())
    observe_account(store, dict(worker="worker", platform="xiaohongshu", state="logged_in", account_id="me"))
    decide(store, ident, "generate")
    decide(store, ident, "approve")
    decide(store, ident, "execute")
    first = store.claim("worker")
    message_review.check_execution(store, first["id"], "worker", submitting=True)
    store.acknowledge(first["id"], "worker", {"state": "unknown", "verified": {}})
    execution_pause.pause(store, {"error_code": "BROWSER_UNAVAILABLE", "error": "旧的数据库繁忙回执"})
    monkeypatch.setattr(workflow, "browser", lambda *args: {"state": "logged_in" if logged_in else "unknown", "account_id": "me"})
    app = FastAPI()
    app.include_router(router)
    with TestClient(app, raise_server_exceptions=False) as client:
        result = client.post("/messages/" + ident, json={"operation": "verify_review", "revision": messages.detail(store, ident)["revision"]})
    if logged_in:
        assert result.status_code == 200, result.text
        assert store.claim("worker")["payload"]["verify_only"]
    else:
        assert result.status_code == 409, result.text
        assert execution_pause.block(store)


@pytest.mark.parametrize("lease", ["none", "active", "expired"])
def test_worker_precheck_reads_takeover_while_directory_has_a_writer(tmp_path, monkeypatch, lease):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from plugins.operations import readiness
    from plugins.operations.dashboard.browser_api import router

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like"], store=Store())
    decide(store, ident, "generate")
    decide(store, ident, "approve")
    decide(store, ident, "execute")
    command = store.claim("desktop")
    if lease != "none":
        readiness.takeover(store, "operator", True)
    if lease == "expired":
        with store.workspace.connection() as db:
            db.execute("UPDATE account_holds SET seen=0 WHERE worker='operator'")

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client, store.workspace.connection() as writer:
        writer.execute("BEGIN IMMEDIATE")
        result = client.post("/worker/message-review-check",
                             json={"command_id": command["id"], "worker": "desktop", "submitting": False})
        if lease == "active":
            assert result.status_code == 400 and "人工接管" in result.text
        else:
            assert result.status_code == 200, result.text

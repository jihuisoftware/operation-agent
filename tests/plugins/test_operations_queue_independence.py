"""Independent queue entries keep moving, without replaying an interrupted action."""

import time
from datetime import UTC, datetime

import pytest

from plugins.operations import execution_pause, notification_intake, runtime, workflow
from plugins.operations.policy import local_day
from tests.plugins.test_operations_execution_pause import configured


def interrupt(store, code="COMMAND_EXPIRED"):
    day = local_day(store.policy()[1])
    run = store.start_run(day, "dm", "poll:08:55", 1)
    execution_pause.pause(
        store,
        {
            "error_code": code,
            "error": "旧任务未完成",
            "submitted": False,
            "dispatch_state": "not_started",
        },
    )
    store.finish_run(run, "paused", "旧任务未完成")
    return run


@pytest.mark.parametrize(
    "code", ["COMMAND_EXPIRED", "BROWSER_UNAVAILABLE", "SYSTEM_SUSPENDED"]
)
def test_manual_read_does_not_need_the_old_command_or_resume_it(
    tmp_path, monkeypatch, code
):
    from plugins.operations import login_status

    store = configured(tmp_path, monkeypatch)
    version, policy = store.policy()
    store.configure({**policy, "account_id": ""}, version)
    run = interrupt(store, code)
    original = execution_pause.block(store)
    store.claim("worker", busy=True)
    login_status.observe(
        store,
        {
            "worker": "worker",
            "platform": "xiaohongshu",
            "state": "logged_in",
            "account_id": "account",
        },
    )

    def desktop(owner, kind, payload):
        assert kind == "account" and payload["readonly_inventory"] == "notifications"
        command = owner.enqueue(kind, payload)
        assert owner.claim("worker")["id"] == command
        result = {
            "state": "logged_in",
            "account_id": "account",
            "notification_source": payload["notification_source"],
            "items": [],
        }
        owner.acknowledge(command, "worker", result)
        return result

    monkeypatch.setattr(notification_intake, "browser", desktop)
    assert notification_intake.sync(store) == {"reply": 0, "reaction": 0}
    assert execution_pause.block(store) == original
    assert execution_pause.load(store, run)["state"] == "paused"


def test_expired_task_does_not_stop_queued_or_new_work(tmp_path, monkeypatch):
    from plugins.operations.workspace_broker import poll

    store = configured(tmp_path, monkeypatch)
    first = store.enqueue("account", {})
    second = store.enqueue("inbox", {"kind": "comment", "account_id": "account"})
    with store.connection() as db:
        db.execute("UPDATE commands SET expires=? WHERE id=?", (time.time() - 1, first))
    result = poll(store.workspace, store.scope["account"], "desktop", False)
    assert result["command"] and result["command"]["id"] == second
    assert not result["execution_block"]
    store.acknowledge(second, "desktop", {"items": []})
    assert store.command(first)["state"] == "interrupted"
    assert store.command(first)["result"]["cause_command_id"] == first
    third = store.enqueue("inbox", {"kind": "reply", "account_id": "account"})
    assert store.claim("desktop")["id"] == third


@pytest.mark.parametrize("scheduled", [True, False])
def test_manual_batch_runs_independent_steps_after_browser_pause(
    tmp_path, monkeypatch, scheduled
):
    from plugins.operations import runtime_resume

    store = configured(tmp_path, monkeypatch)
    store.claim("desktop", busy=True)
    seen = []

    def interact(owner, *args, kinds):
        seen.append(kinds)
        if kinds == ("comment",) and seen.count(kinds) == 1:
            reason = {
                "error_code": "COMMAND_EXPIRED",
                "error": "超时",
                "submitted": False,
                "dispatch_state": "not_started",
            }
            execution_pause.pause(owner, reason)
            raise execution_pause.ExecutionPaused(reason)
        return "收到消息"

    monkeypatch.setattr(workflow, "interact", interact)
    monkeypatch.setattr(
        workflow,
        "browser",
        lambda *args: {"state": "logged_in", "account_id": "account"},
    )
    now = datetime.now(UTC)
    for _ in range(3 if scheduled else 1):
        detail = runtime.tick(store, now, request_id="queue", scheduled=scheduled)
    assert seen == [("comment",), ("dm",)]
    with store.connection() as db:
        assert dict(db.execute("SELECT stage,state FROM runs")) == {
            "comments": "paused",
            "dm": "completed",
            "report": "completed",
        }
    assert "已暂停" in detail
    assert any(r["id"].endswith("manual:queue") for r in store.objects("report"))
    (pause,) = store.objects("execution_pause")
    assert pause["manual_run_id"] == "queue"
    key = pause["run_id"]
    result = runtime_resume.resume(
        key, {"request_id": "resume-one", "expected_revision": pause["revision"]}, store
    )
    assert result["state"] == "completed"
    assert seen == [("comment",), ("dm",), ("comment",)]
    assert [row["stage"] for row in result["attempt_steps"]] == ["comments"]


def test_independent_weibo_read_ignores_desktop_history_but_checks_hold(
    tmp_path, monkeypatch
):
    from plugins.operations import weibo_notifications
    from plugins.operations.readiness import takeover

    store = configured(tmp_path, monkeypatch)
    version, policy = store.policy()
    store.configure({**policy, "notification_platforms": ["weibo"]}, version)
    execution_pause.pause(
        store, {"error_code": "AUTH_REQUIRED", "error": "小红书登录过期"}
    )
    old = execution_pause.block(store)
    reads = []

    def read(owner, kind, payload):
        assert kind == "account" and payload["readonly_inventory"] == "weibo_notifications"
        reads.append(payload["expected_uid"])
        if len(reads) == 2:
            # Admission releases an earlier hold. A new takeover must still stop intake.
            takeover(owner, "worker", True)
        return {
            "notification_platform": "weibo",
            "platform_identity": "123",
            "groups": {source: [] for source in payload["notification_sources"]},
        }

    monkeypatch.setattr(weibo_notifications, "browser", read)
    assert notification_intake.sync(store, platform="weibo") == {
        "reply": 0,
        "reaction": 0,
    }
    with pytest.raises(ValueError, match="接管"):
        notification_intake.sync(store, platform="weibo")
    assert reads == ["", "123"] and execution_pause.block(store) == old


def test_unsubmitted_selector_failure_does_not_disable_new_commands(
    tmp_path, monkeypatch
):
    store = configured(tmp_path, monkeypatch)
    first = store.enqueue("inbox", {"kind": "reply", "account_id": "account"})
    assert store.claim("desktop")["id"] == first
    store.acknowledge(
        first,
        "desktop",
        {
            "state": "blocked",
            "error": "找不到元素",
            "submitted": False,
            "dispatch_state": "read_only",
        },
    )
    second = store.enqueue("inbox", {"kind": "reply", "account_id": "account"})
    assert store.claim("desktop")["id"] == second


def test_expiring_command_cannot_override_a_live_account_change(tmp_path, monkeypatch):
    store = configured(tmp_path, monkeypatch)
    first = store.enqueue("account", {})
    store.enqueue("inbox", {"kind": "comment", "account_id": "account"})
    execution_pause.pause(store, {"error_code": "ACCOUNT_CHANGED", "error": "账号变化"})
    with store.connection() as db:
        db.execute("UPDATE commands SET expires=? WHERE id=?", (time.time() - 1, first))
    assert store.claim("desktop") is None
    assert execution_pause.dispatch_block(store)["error_code"] == "ACCOUNT_CHANGED"

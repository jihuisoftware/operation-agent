"""Login transitions are scoped to the browser partition, not the selected topic."""
from datetime import datetime

from fastapi import FastAPI
from starlette.testclient import TestClient

from plugins.operations import browser_evidence, login_history, login_status, workspace_execution
from plugins.operations.dashboard.worker_api import router
from plugins.operations.store import Store
from plugins.operations.workspaces import Workspaces


def enable(store):
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, goal="核验", topic="登录记录")
    policy["modules"]["research"] = True
    store.configure(policy, version)


def test_history_keeps_repeated_manual_checks_and_filters_by_platform(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    path = "/platforms/login-history"
    with TestClient(app) as client:
        client.post("/worker/poll", json={"worker": "desktop", "busy": True}).raise_for_status()
        observation = {"worker": "desktop", "platform": "xiaohongshu", "state": "logged_in", "account_id": "private-id"}
        client.post("/platforms/observe", json=observation).raise_for_status()
        client.post("/platforms/observe", json={**observation, "manual": True}).raise_for_status()
        client.post("/worker/poll", json={"worker": "reopened", "busy": True}).raise_for_status()
        client.post("/platforms/observe", json={**observation, "worker": "reopened"}).raise_for_status()
        client.post("/platforms/observe", json={**observation, "account_id": "another"}).raise_for_status()
        assert client.post("/platforms/observe", json={**observation, "signal": "cookie=secret"}).status_code == 400
        client.post("/platforms/observe", json={**observation, "state": "logged_out", "signal": "expired"}).raise_for_status()
        client.post("/platforms/observe", json={**observation, "platform": "zhihu"}).raise_for_status()
        response = client.get(path, params={"platform": "xiaohongshu"})
        assert "private-id" not in response.text and "another" not in response.text
        expired, switched, repeat, first = response.json()["items"]
        assert repeat["source"] == "运营平台 · 手动检查"
        assert repeat["state"] == repeat["previous"] == "logged_in"
        assert expired["state"] == "logged_out" and expired["previous"] == "logged_in"
        assert "失效" in expired["reason"] and "切换" in switched["reason"]
        assert first["source"] == "运营平台 · 自动检查" and datetime.fromisoformat(first["at"]).tzinfo
        assert first["previous"] == "unchecked"
        assert client.get(path, params={"before": expired["id"]}).json()["items"] == [switched, repeat, first]
        assert client.get(path).json()["items"][0]["name"] == "知乎"
        client.post("/platforms/observe", json=observation).raise_for_status()
        restored = client.get(path).json()["items"][0]
        assert restored["previous"] == "logged_out" and "账号切换" in restored["reason"]


def test_task_step_and_failure_follow_the_same_timeline(tmp_path):
    store = Store(tmp_path / "login.db")
    enable(store)
    command = store.enqueue("inbox", {"account_id": "mine", "kind": "reply"})
    assert store.claim("desktop")["id"] == command
    browser_evidence.record_step(store, command, "desktop", {
        "sequence": 1, "phase": "completed", "name": "account",
        "result": {"state": "logged_in", "account_id": "mine"},
    })
    for _ in range(2):
        login_history.task_check(store, {"id": command, "worker": "desktop", "state": "logged_in", "stage": "during"})
    store.acknowledge(command, "desktop", {"state": "blocked", "error_code": "AUTH_REQUIRED",
                                          "error": "private page content", "login_signal": "login_button"})
    login_status.observe(store, {"worker": "desktop", "platform": "xiaohongshu", "state": "logged_out"})
    login_status.observe(store, {"worker": "desktop", "platform": "xiaohongshu", "state": "verification"})
    history = login_history.history(Store(store.path))
    assert "private page content" not in str(history)
    verification, expired, check_two, check_one, ready = history["items"]
    assert expired["state"] == "logged_out"
    assert verification["previous"] == "logged_out" and verification["state"] == "verification"
    assert expired["source"].startswith("任务中") and "登录按钮" in expired["reason"]
    assert check_one["state"] == check_two["state"] == ready["state"] == "logged_in"
    assert check_one["source"] == check_two["source"] == "任务中 · 接收消息"
    assert ready["source"] == "任务前 · 接收消息"


def test_task_ack_does_not_repeat_a_recorded_check(tmp_path):
    store = Store(tmp_path / "login.db")
    enable(store)
    for _ in range(2):
        command = store.enqueue("account", {})
        assert store.claim("desktop")["id"] == command
        result = {"state": "logged_in", "account_id": "mine"}
        browser_evidence.record_step(store, command, "desktop", {
            "sequence": 2, "phase": "completed", "name": "account", "result": result,
        })
        store.acknowledge(command, "desktop", result)
    assert len(login_history.history(store)["items"]) == 2


def test_task_login_in_another_topic_and_partition_isolation(tmp_path):
    directory = Workspaces(tmp_path)
    store = directory.store()
    sibling = directory.create("同账号", business=store.scope["business_id"])
    shared = directory.store(sibling["business_id"], sibling["topic_id"])
    enable(store)
    for result in ({"state": "logged_in", "account_id": "me"},
                   {"state": "blocked", "error_code": "BROWSER_UNAVAILABLE", "login_signal": "blank"}):
        command = store.enqueue("account", {"resume_probe": True})
        assert store.claim("desktop")["id"] == command
        store.acknowledge(command, "desktop", result)
    blank, logged_in = login_history.history(shared)["items"]
    assert blank["state"] == "unknown" and "空白" in blank["reason"]
    assert logged_in["state"] == "logged_in"
    other = directory.create("独立账号")
    assert login_history.history(directory.store(other["business_id"], other["topic_id"]))["items"] == [blank, logged_in]
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES ('isolated')")
    workspace_execution.link_account(directory, other["business_id"], "isolated")
    assert not login_history.history(directory.store(other["business_id"], other["topic_id"]))["items"]


def test_non_xhs_task_receipts_do_not_turn_generic_failures_into_logout(tmp_path):
    store = Store(tmp_path / "login.db")
    enable(store)
    for result in (
        {"notification_platform": "weibo", "platform_identity": "123", "groups": {}},
        {"state": "blocked", "error_code": "BROWSER_UNAVAILABLE"},
        {"error": "未核对账号", "login_signal": "mismatch"},
    ):
        command = store.enqueue("account", {"readonly_inventory": "weibo_notifications", "resume_probe": True})
        assert store.claim("desktop")["id"] == command
        store.acknowledge(command, "desktop", result)
    mismatch, success = login_history.history(store)["items"]
    assert mismatch["state"] == "mismatch" and success["state"] == "logged_in"
    assert mismatch["platform"] == success["platform"] == "weibo"
    assert "接收平台通知" in success["source"]

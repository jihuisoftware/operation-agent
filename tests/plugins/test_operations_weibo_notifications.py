"""Weibo is an explicit read-only sync, separate from XHS and Zhihu."""

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from plugins.operations import messages, notification_intake, weibo_notifications
from plugins.operations.dashboard.message_api import router
from plugins.operations.interaction import authorization
from plugins.operations.store import Store


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(
        enabled=True,
        paused=False,
        topic="消息",
        goal="接收",
        account_id="xhs",
        notification_platforms=["weibo"],
    )
    policy["modules"].update(dm=True, follow=True)
    policy["receive"] = {"reply": True, "dm": False, "follow": True}
    store.configure(policy, version)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield store, client


def test_manual_weibo_sync_and_account_filters(inbox, monkeypatch):
    store, client = inbox
    user = "123"
    calls = []

    def read(_store, kind, payload):
        assert kind == "account" and payload["readonly_inventory"] == "weibo_notifications"
        sources = payload["notification_sources"]
        expected_uid = payload["expected_uid"]
        assert expected_uid == ("123" if calls else "")
        calls.append(list(sources))
        return {
            "notification_platform": "weibo",
            "platform_identity": user,
            "groups": {
                source: [{"id": "same", "text": "评论内容", "time_label": "2026-11-26"}]
                for source in sources
            },
        }

    monkeypatch.setattr(weibo_notifications, "browser", read)
    for platform, identity in (("zhihu", "123"), ("xiaohongshu", "xhs")):
        messages.read_items(
            store,
            "reply",
            identity,
            [{"id": "same", "text": platform}],
            auto=False,
            day="2026-11-26",
            platform=platform,
        )
    for _ in range(2):
        response = client.post(
            "/messages/sync-notifications", json={"platform": "weibo"}
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"reply": 1, "reaction": 1, "follow": 1}
    assert client.get("/messages").json()["total"] == 5
    for platform in ("xiaohongshu", "zhihu"):
        assert (
            client.get("/messages", params={"platform": platform}).json()["total"] == 1
        )
    for source in notification_intake.SOURCES:
        (row,) = client.get(
            "/messages", params={"platform": "weibo", "source": source}
        ).json()["items"]
        assert (
            row["platform"],
            row["kind"],
            row["platform_time"],
            row["flow_state"],
        ) == ("weibo", source, "2026-11-26", None)
        detail = client.get("/messages/" + row["id"]).json()
        assert detail["account"] == "123"
        assert (
            client.post(
                "/messages/" + row["id"],
                json={"operation": "generate", "revision": row["revision"]},
            ).status_code
            == 400
        )
    assert (
        client.get("/messages?state=flow_generate&platform=weibo").json()["total"] == 0
    )
    version, policy = store.policy()
    assert not authorization.eligible(policy)
    notification_intake.receive_selected(store, policy, version, None)
    assert len(calls) == 2
    user = "456"
    assert (
        client.post(
            "/messages/sync-notifications", json={"platform": "weibo"}
        ).status_code
        == 400
    )
    assert client.get("/messages?platform=weibo").json()["total"] == 3
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
        assert not db.execute("SELECT 1 FROM actions").fetchone()


def test_validates_sources_and_policy_before_saving(inbox, monkeypatch):
    store, client = inbox
    version, policy = store.policy()
    policy.update(receive_reactions=False)
    policy["receive"]["follow"] = False
    store.configure(policy, version)

    def read(_store, kind, payload):
        assert kind == "account" and payload["readonly_inventory"] == "weibo_notifications"
        sources = payload["notification_sources"]
        assert list(sources) == ["reply"]
        version, policy = store.policy()
        store.configure({**policy, "notification_platforms": []}, version)
        return {"notification_platform": "weibo", "platform_identity": "123", "groups": {"reply": [{"id": "1", "text": "测试"}]}}

    monkeypatch.setattr(weibo_notifications, "browser", read)
    for _ in range(2):
        assert (
            client.post(
                "/messages/sync-notifications", json={"platform": "weibo"}
            ).status_code
            == 400
        )
    assert client.get("/messages").json()["total"] == 0


def test_manual_sync_uses_account_worker_and_reports_missing_tabs(inbox):
    from concurrent.futures import ThreadPoolExecutor
    from tests.waiting import wait_until

    store, client = inbox
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, "/messages/sync-notifications", json={"platform": "weibo"})
        command = wait_until(lambda: store.claim("desktop") or future.done(), timeout=8)
        assert isinstance(command, dict), future.result().text
        store.acknowledge(command["id"], "desktop", {
            "notification_platform": "weibo", "platform_identity": "123",
            "groups": {"reply": [{"id": "r", "text": "内容"}]},
            "missing": ["赞", "新增关注"],
        })
        response = future.result(timeout=8)
    assert command["kind"] == "account"
    assert command["payload"]["readonly_inventory"] == "weibo_notifications"
    assert command["payload"]["intake_version"] == store.policy()[0]
    assert response.json()["reply"] == 1
    assert "新增关注" in response.json()["warning"]
    assert messages.listing(store, platform="weibo", account_view=True)["total"] == 1

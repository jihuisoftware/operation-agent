"""The user's manual web inbox is scoped to confirmed, registered account pages."""
import pytest

from plugins.operations import login_status, manual_platforms, messages, notification_intake, site_notifications
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from plugins.operations.store import Store


@pytest.mark.parametrize("key", ["douyin", "wechat", "bilibili", "custom"])
def test_site_inbox_roundtrip(tmp_path, monkeypatch, key):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="消息", goal="接收", publish_method="hybrid")
    policy["modules"]["dm"] = True
    version = store.configure(policy, version)
    owner = {"account_id": store.scope["account"], "business_id": store.scope["business_id"]}
    if key == "custom":
        result = manual_platforms.change(store.workspace, {**owner, "action": "add_platform",
                                         "name": "比赛站", "url": "https://events.example/"})
        key = result["manual_platforms"][0]["id"]
    assert store.claim("desk", web_protocol=1) is None
    save_pull_platforms({"platforms": [key]})
    with pytest.raises(ValueError, match="登录"):
        notification_intake.sync(store, platform=key)
    current = {"platform": key, "worker": "desk", "state": "logged_in", "account_id": "person"}
    login_status.observe(store, current)
    catalog = login_status.catalog(store)
    row, = [p for p in catalog["platforms"] + catalog.get("manual_platforms", []) if p["id"] == key]
    assert row["state"] == "logged_in"

    def execute(store, kind, payload):
        ident = store.enqueue(kind, payload)
        cmd = store.claim("desk", web_protocol=1)
        assert cmd["id"] == ident and cmd["intent"] == "notifications.read"
        assert cmd["payload"]["platform"] == key
        body = {"id": ident, "worker": "desk", "platform": key, "identity": "person"}
        assert site_notifications.check(store, body)["ok"]
        with pytest.raises(ValueError):
            site_notifications.check(store, {**body, "identity": "someone-else"})
        data = {"notification_platform": key, "platform_identity": "person",
                "groups": {"reply": [{"id": "comment-123", "text": "新的评论"}]}}
        store.acknowledge(ident, "desk", data)
        return data

    monkeypatch.setattr("plugins.operations.workflow.browser", execute)
    for _ in range(2):
        assert notification_intake.sync(store, platform=key)["reply"] == 1
    page = messages.listing(store, kind="reply", account_view=True, platform=key)
    item, = page["items"]
    assert item["platform"] == key and item["platform_name"] == row["name"]
    assert item["flow_state"] is None and item["state"] == "manual"
    assert messages.listing(store, account_view=True, platform="xiaohongshu")["total"] == 0
    assert messages.listing(store, account_view=True, state="flow_generate")["total"] == 0
    login_status.observe(store, {**current, "state": "logged_out", "account_id": ""})
    with pytest.raises(ValueError, match="登录"):
        notification_intake.sync(store, platform=key)
    assert messages.listing(store, account_view=True)["total"] == 1
    if key.startswith("manual-"):
        manual_platforms.change(store.workspace, {**owner, "action": "remove_platform", "id": key})
        with pytest.raises(ValueError, match="移除"):
            login_status.observe(store, current)


def test_unrecognized_source_is_not_imported():
    with pytest.raises(ValueError):
        site_notifications.normalize({"notification_platform": "douyin", "platform_identity": "person",
                                      "groups": {"dm": []}}, "douyin", ["reply"], "抖音")

"""Exercise opt-in inbox runs using real account bindings, queue claims and message storage."""

import pytest

from plugins.operations import login_status, manual_platforms, messages, workflow
from plugins.operations.dashboard.workspace_api import save_pull_platforms
from plugins.operations.outcomes import describe
from plugins.operations.policy import local_day
from plugins.operations.store import Store


def setup_sites(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    page = manual_platforms.change(store.workspace, {
        "action": "add_platform", "name": "读者社区", "url": "https://reader.example/",
        "business_id": store.scope["business_id"], "account_id": store.scope["account"],
    })["manual_platforms"][0]["id"]
    sites = ["bilibili", "douyin", "wechat", "weibo", page]
    save_pull_platforms({"platforms": sites})
    assert store.claim("desk", web_protocol=1) is None
    for site in sites:
        observe(store, site)
    version, policy = store.policy()
    policy.update(enabled=True, topic="社区运营", goal="接收读者留言", notification_platforms=["weibo"],
                  receive_reactions=False)
    policy["modules"]["dm"] = True
    store.configure(policy, version)
    return store, sites


def observe(store, site, account="123"):
    login_status.observe(store, {"platform": site, "worker": "desk", "state": "logged_in", "account_id": account})


def authorize(store):
    from plugins.operations import scheduled_inboxes
    version, policy = store.policy()
    with store.connection() as db:
        policy["scheduled_inboxes"] = {row["site"]: row["binding"] for row in scheduled_inboxes.options(store, db)}
    store.configure(policy, version)


def run(store):
    version, policy = store.policy()
    assert store.lease("scheduled")
    try:
        return describe("dm", workflow.interact(store, policy, local_day(policy), version, kinds=("dm",)))
    finally:
        store.release("scheduled")


def worker(calls, change=None):
    def execute(store, kind, payload):
        from plugins.operations import site_notifications
        assert kind == "account" and payload["notification_sources"] == ["reply"]
        ident = store.enqueue(kind, payload)
        cmd = store.claim("desk", web_protocol=1)
        assert cmd["id"] == ident and cmd["intent"] == "notifications.read"
        site = payload.get("platform", "weibo")
        calls.append(site)
        assert payload.get("expected_identity", payload.get("expected_uid")) == "123"
        body = {"id": ident, "worker": "desk", "platform": site, "identity": "123"}
        if site != "weibo":
            assert site_notifications.check(store, body)["ok"]
        if change:
            change(store, body)
        result = {"notification_platform": site, "platform_identity": "123",
                  "groups": {"reply": [{"id": "same", "text": "读者留言"}]}}
        store.acknowledge(ident, "desk", result)
        return result
    return execute


def test_multi_site_recurring_inbox_is_explicit_and_never_sends(tmp_path, monkeypatch):
    store, sites = setup_sites(tmp_path, monkeypatch)
    calls = []
    execute = worker(calls)
    monkeypatch.setattr(workflow, "browser", execute)
    monkeypatch.setattr("plugins.operations.weibo_notifications.browser", execute)
    run(store)
    assert calls == []
    authorize(store)
    for _ in range(2):
        state, detail = run(store)
        assert state == "completed" and "读者社区" in detail
    assert sorted(calls) == sorted(sites * 2)
    for site in sites:
        item, = messages.listing(store, account_view=True, platform=site)["items"]
        assert item["state"] == "manual" and item["flow_state"] is None
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()


def test_stale_account_and_mid_read_revocation_do_not_block_other_sites(tmp_path, monkeypatch):
    store, sites = setup_sites(tmp_path, monkeypatch)
    authorize(store)
    observe(store, "douyin", "different")
    calls = []

    def revoke(store, body):
        if body["platform"] == "bilibili":
            from plugins.operations.site_notifications import check
            save_pull_platforms({"platforms": [s for s in sites if s != "bilibili"]})
            with pytest.raises(ValueError):
                check(store, body)

    execute = worker(calls, revoke)
    monkeypatch.setattr(workflow, "browser", execute)
    monkeypatch.setattr("plugins.operations.weibo_notifications.browser", execute)
    state, detail = run(store)
    assert state == "needs_attention" and "抖音" in detail and "B 站" in detail
    assert "douyin" not in calls
    assert messages.listing(store, account_view=True, platform="bilibili")["total"] == 0
    assert messages.listing(store, account_view=True, platform="wechat")["total"] == 1


def test_scheduler_recovers_at_next_interval_when_default_platform_is_offline(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from plugins.operations import runtime

    store, sites = setup_sites(tmp_path, monkeypatch)
    authorize(store)
    version, policy = store.policy()
    policy["notification_platforms"].append("xiaohongshu")
    store.configure(policy, version)
    calls = []
    monkeypatch.setattr(workflow, "browser", worker(calls))
    now = datetime.fromisoformat(local_day(policy) + "T10:00:00+08:00")
    runtime.tick(store, now, scheduled=True)
    assert sorted(calls) == sorted(sites)
    with store.connection() as db:
        row = db.execute("SELECT state,detail FROM runs WHERE stage='dm'").fetchone()
        assert row["state"] == "needs_attention" and "小红书" in row["detail"]
    runtime.tick(Store(), now, scheduled=True)
    assert len(calls) == len(sites)
    runtime.tick(Store(), now + timedelta(minutes=policy["inbox_interval"]), scheduled=True)
    assert len(calls) == len(sites) * 2


def test_consent_must_match_live_topic_and_invalidates_on_revoke_restore(tmp_path, monkeypatch):
    store, sites = setup_sites(tmp_path, monkeypatch)
    version, policy = store.policy()
    policy["scheduled_inboxes"] = {"douyin": "f" * 64}
    with pytest.raises(ValueError, match="收件"):
        store.configure(policy, version)
    authorize(store)
    calls = []

    def restore(store, body):
        if body["platform"] == "wechat":
            save_pull_platforms({"platforms": []})
            save_pull_platforms({"platforms": sites})

    monkeypatch.setattr(workflow, "browser", worker(calls, restore))
    state, _ = run(store)
    assert state == "needs_attention"
    assert not messages.listing(store, account_view=True, platform="wechat")["items"]


def test_copying_a_topic_never_copies_standing_inbox_permissions(tmp_path, monkeypatch):
    store, _ = setup_sites(tmp_path, monkeypatch)
    authorize(store)
    copied = store.workspace.create("新主题", business=store.scope["business_id"], copy_topic=store.scope["id"])
    other = store.workspace.store(copied["business_id"], copied["topic_id"])
    assert not other.policy()[1]["scheduled_inboxes"]
    assert store.policy()[1]["scheduled_inboxes"]


def test_abandoned_scheduled_read_cannot_run_under_the_next_lease(tmp_path, monkeypatch):
    from plugins.operations import scheduled_inboxes

    store, _ = setup_sites(tmp_path, monkeypatch)
    authorize(store)
    assert store.lease("first")
    payload = scheduled_inboxes._request(store, "wechat", store.policy()[0], ["reply"])
    command = store.enqueue("account", payload)
    store.release("first")
    assert store.lease("next")
    assert store.claim("desk", web_protocol=1) is None
    assert store.command(command)["result"]["error_code"] == "INBOX_CHANGED"

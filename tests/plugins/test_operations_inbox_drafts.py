"""Only new public comments on separately authorized sites may reach a text-only turn."""

from datetime import datetime, timedelta
import json

import pytest

from plugins.operations import messages, runtime, workflow
from plugins.operations.dashboard import message_api
from plugins.operations.policy import local_day
from plugins.operations.store import Store
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_scheduled_inboxes import authorize, setup_sites, worker


def setup_drafting(tmp_path, monkeypatch, selected):
    store, sites = setup_sites(tmp_path, monkeypatch)
    authorize(store)
    version, policy = store.policy()
    policy["inbox_drafts"] = [site for site in sites if site in selected or (site.startswith("manual-") and "custom" in selected)]
    store.configure(policy, version)
    now = datetime.fromisoformat(local_day(policy) + "T10:00:00+08:00")
    monkeypatch.setattr(workflow, "browser", worker([]))
    return store, now, sites


def detail(site):
    row, = message_api.listing(source="reply", platform=site)["items"]
    return message_api.detail(row["id"])


def test_independent_consent_dedup_and_review(tmp_path, monkeypatch):
    store, now, sites = setup_drafting(tmp_path, monkeypatch, {"custom", "douyin", "weibo"})
    calls = record_agent_requests(monkeypatch, lambda _: {"reply": "收到，谢谢你的建议！"})
    runtime.tick(store, now, scheduled=True)
    assert len(calls) == 3
    for wire in calls:
        assert json.loads(wire[-1]["content"]) == {"comment": "读者留言", "fact": ""}
    for site in ("weibo", "douyin", sites[-1]):
        summary, = message_api.listing(source="reply", platform=site)["items"]
        assert summary["draft_state"] == "suggested" and "site_reply" not in summary
        row = detail(site)
        assert row["site_reply"]["state"] == "suggested"
        assert row["state"] == "manual" and not row["flow_state"]
        message_api.update(row["id"], dict(operation="site_review", revision=row["revision"],
                                            review=row["site_reply"]["review"], text="谢谢建议！"))
        assert detail(site)["site_reply"]["state"] == "reviewed"
    assert detail("wechat")["site_reply"]["state"] == "available"
    runtime.tick(Store(), now + timedelta(hours=3), scheduled=True)
    assert len(calls) == 3
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("change", ["take", "revoke"])
def test_late_result_discarded(tmp_path, monkeypatch, change):
    store, now, _ = setup_drafting(tmp_path, monkeypatch, {"douyin"})

    def respond(_):
        if change == "take":
            row = detail("douyin")
            message_api.update(row["id"], {"operation": "take", "revision": row["revision"]})
        else:
            version, policy = store.policy()
            store.configure({**policy, "inbox_drafts": []}, version)
        return {"reply": "不应保存的回复"}

    calls = record_agent_requests(monkeypatch, respond)
    runtime.tick(store, now, scheduled=True)
    assert len(calls) == 1
    assert detail("douyin")["site_reply"]["state"] == "available"
    assert not any(draft.get("text") for draft in store.objects("site_reply_draft"))


def test_no_provider_for_sensitive_text_or_previous_messages(tmp_path, monkeypatch):
    store, now, _ = setup_drafting(tmp_path, monkeypatch, {"wechat"})
    calls = record_agent_requests(monkeypatch, lambda _: {"reply": "不应生成"})
    execute = worker([])

    def with_sensitive(owner, kind, payload):
        result = execute(owner, kind, payload)
        if payload.get("platform") == "wechat":
            result["groups"]["reply"][0]["text"] = "电话 13800000000"
        return result

    monkeypatch.setattr(workflow, "browser", with_sensitive)
    runtime.tick(store, now, scheduled=True)
    version, policy = store.policy()
    store.configure({**policy, "inbox_drafts": ["weibo"]}, version)
    runtime.tick(Store(), now + timedelta(hours=3), scheduled=True)
    assert not calls
    assert detail("wechat")["site_reply"]["state"] == "unavailable"


def test_bounded_across_sites_and_questions_are_not_counted_as_replies(tmp_path, monkeypatch):
    store, now, sites = setup_drafting(tmp_path, monkeypatch, {"douyin", "weibo", "wechat", "bilibili", "custom"})
    calls = record_agent_requests(monkeypatch, lambda _: {"question": "周末是否营业？"})
    runtime.tick(store, now, scheduled=True)
    assert len(calls) == 3
    states = [detail(site)["site_reply"]["state"] for site in sites]
    assert states.count("question") == 3 and states.count("available") == 2
    with store.connection() as db:
        result = db.execute("SELECT state,detail FROM runs WHERE stage='dm'").fetchone()
        assert result["state"] == "needs_attention"
        assert "需补充事实 3 条" in result["detail"] and "留待人工处理 2 条" in result["detail"]

"""Independent read-only peer research across actual plan, queue and article boundaries."""
from copy import deepcopy

import pytest

from plugins.operations import content, content_writer, daily_tasks, login_status, model, organization_catalog
from plugins.operations import peer_study, topics, workflow, workspace_broker, automatic_review
from plugins.operations.policy import DEFAULT, local_day, validate_policy
from plugins.operations.workspaces import Workspaces
from tests.plugins.operations_support import editorial_outline, prepare_materials


def configured(tmp_path):
    store = Workspaces(tmp_path).store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="荷兰猪", goal="分享养宠日常", account_id="me")
    policy["modules"].update(peer_study=True, topics=True, content=True)
    store.configure(policy, 0)
    workspace_broker.poll(store.workspace, store.scope["account"], "web", True, read_protocol=2)
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": "logged_in", "account_id": "me"})
    return store


def test_existing_plans_dont_start_peer_search():
    legacy = deepcopy(DEFAULT)
    legacy["modules"].pop("peer_study", None)
    legacy["times"].pop("peer_study", None)
    legacy["modules"]["research"] = True
    assert not validate_policy(legacy)["modules"]["peer_study"]


def test_peer_only_dispatch_through_article(tmp_path, monkeypatch):
    store = configured(tmp_path)
    version, policy = store.policy()
    day = local_day(policy)
    stages = list(daily_tasks.internal_slots(store, policy, day))
    assert [stage for stage, _ in stages] == ["peer_study", "topics"]
    identity = store.start_run(day, *stages[0], version)
    ids = ["a" * 24, "b" * 24]
    urls = [f"https://www.xiaohongshu.com/search_result/{key}?xsec_token=secret" for key in ids]
    samples = [{"id": ids[0], "likes": ""}, {"id": ids[1], "likes": "1.2万"}]
    search = {"account_id": "me", "ready": True, "urls": urls, "samples": samples,
              "observation": {"platform": "xiaohongshu", "intent": "content.search", "ids": ids}}
    with pytest.raises(ValueError, match="采集规则"):
        store.enqueue("account", {"readonly_inventory": "xiaohongshu_collection", "account_id": "me",
                                  "operation": "search", "keyword": "荷兰猪", "limit": 5})

    store.put("source", {"day": day, "text": "曾经采集的网页", "url": "https://example.org/old",
                         "scope_topic": policy["topic"]}, "ordinary")
    prepare_materials(store, policy, day, monkeypatch)
    reads = []

    def browser(store, kind, payload):
        assert payload["readonly_inventory"] == "xiaohongshu_peers"
        key = store.enqueue(kind, payload)
        command = workspace_broker.poll(store.workspace, store.scope["account"], "web", False,
                                        read_protocol=2)["command"]
        assert command["id"] == key
        if payload["operation"] == "search":
            with pytest.raises(ValueError):
                store.acknowledge(key, "web", dict(search, samples=samples[::-1]), read_attempt=command["read_attempt"])
            result = search
        else:
            reads.append(payload["url"])
            title = "换窝观察" if reads[-1] == urls[1] else "喂草观察"
            result = {"account_id": "me", "url": payload["url"], "ready": True,
                      "title": title, "text": "荷兰猪" + title + "，记录宠物的反应。"}
        store.acknowledge(key, "web", result, read_attempt=command["read_attempt"])
        return store.command(key)["result"]

    def study(store, policy, day, instruction, data):
        assert [s["likes"] for s in data["sources"]] == ["1.2万", ""]
        return {"items": [dict(source_id=s["id"], category="案例经验", relevant=True, summary=s["title"],
                               facts=[s["text"]], opinions=[], uncertainties=[], keywords=["荷兰猪"],
                               technique="用问句开头", angle="换窝前后的动作对比") for s in data["sources"]]}

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(model, "generate", study)
    result = peer_study.study_peers(store, policy, day, version)
    store.finish_run(identity, "completed", result)
    assert reads == urls[::-1]
    report = organization_catalog.catalog(store, category="运营研究")
    assert report["matching"] == 2 and "secret" not in str(report)
    assert {s["peer_study"]["likes"] for s in report["items"]} == {"1.2万", ""}

    def propose(store, policy, day, instruction, data):
        assert {s["id"] for s in data["sources"]}.isdisjoint({"ordinary"})
        assert all(s["peer_study"]["technique"] == "用问句开头" for s in data["sources"])
        return {"topics": [{"title": "换个窝它会先做什么", "source_ids": [data["sources"][0]["id"]]}]}

    monkeypatch.setattr(topics, "generate", propose)
    topics.generate_topics(store, policy, day, version)
    assert topics.production_topic(store, policy, day)["title"] == "换个窝它会先做什么"

    def turn(session, store, policy, day, stage, instruction, data, validate, **kwargs):
        assert data["sources"][0]["peer_study"]["angle"] == "换窝前后的动作对比"
        if stage == "writing_outline":
            return validate(editorial_outline(data))
        return validate({"title": "小窝变了", "body": "换窝后，你家的小家伙会先做什么？",
                         "source_ids": [data["sources"][0]["id"]], "asset_ids": []})

    monkeypatch.setattr(content_writer, "turn", turn)
    monkeypatch.setattr(automatic_review, "finish_production", lambda *args: {"ready": False})
    content.produce_content(store, policy, day, version)
    assert store.objects("content")[0]["title"] == "小窝变了"


def test_daily_study_alone_searches_once_and_empty_results_never_start_a_web_search(tmp_path, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from plugins.operations import runtime

    store = configured(tmp_path)
    version, policy = store.policy()
    policy["modules"].update(topics=False, content=False)
    store.configure(policy, version)
    day = local_day(policy)
    now = datetime.fromisoformat(day + "T12:00").replace(tzinfo=ZoneInfo(policy["timezone"]))
    searches = []

    def empty_search(store, kind, payload):
        searches.append((kind, payload["readonly_inventory"], payload["operation"]))
        return {"account_id": "me", "ready": True, "urls": [], "samples": []}

    monkeypatch.setattr(workflow, "browser", empty_search)
    monkeypatch.setattr(model, "generate", lambda *args: pytest.fail("empty results must not call AI"))
    monkeypatch.setattr(workflow, "research", lambda *args: pytest.fail("general collection is disabled"))
    for _ in range(2):
        runtime.tick(store, now, scheduled=True)
    assert searches == [("account", "xiaohongshu_peers", "search")]
    assert not store.objects("peer_insight")


def test_restored_read_allowance_reoffers_only_the_quota_skip_once(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from plugins.operations import collection_ledger, organization
    from plugins.operations.outcomes import StageSkipped

    store = configured(tmp_path)
    version, policy = store.policy()
    policy["limits"]["source"] = 1
    version = store.configure(policy, version)
    day = local_day(policy)
    now = datetime.fromisoformat(day + "T12:00").replace(tzinfo=ZoneInfo(policy["timezone"]))

    def available():
        return [s for d, name, s in daily_tasks.available(store, store.policy()[1], now) if name == "peer_study"]

    assert collection_ledger.reserve(store, policy, day, "https://example.org/a") == 1
    [slot] = available()
    run = store.start_run(day, "peer_study", slot, version)
    store.finish_run(run, "skipped", "已达到每日来源读取上限，未发起运营研究")
    assert not available()
    with pytest.raises(StageSkipped, match="1/1"):
        organization.production_evidence(store, policy, day)
    policy["limits"]["source"] = 100
    version = store.configure(policy, version)
    [retry] = available()
    assert retry != slot and available() == [retry]
    run = store.start_run(day, "peer_study", retry, version)
    store.finish_run(run, "completed", "完成")
    policy["limits"]["source"] = 200
    store.configure(policy, version)
    assert not available()
    assert collection_ledger.budget(store, day) == 1

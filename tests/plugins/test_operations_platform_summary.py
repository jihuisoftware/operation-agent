"""Platform summaries are reviewed in the same model pass as their public evidence."""

import pytest

from plugins.operations import (
    collection,
    model,
    operator_plan,
    operator_research,
    platform_discovery,
)
from plugins.operations.operator_memory import decide
from plugins.operations.outcomes import StageSkipped
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def platform(tmp_path, monkeypatch):
    store = Workspaces(tmp_path).store()
    version, policy = store.policy()
    policy.update(enabled=True, topic="荷兰猪", goal="准备喂养指南")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    policy = store.policy()[1]
    source = {
        "url": "https://www.douyin.com/video/1",
        "scope_topic": policy["topic"],
        "day": "2026-12-10",
        "text": "荷兰猪喂食日常，评论有人询问吃什么。",
        "title": "荷兰猪喂食",
    }
    store.put("source", source, "food")
    monkeypatch.setattr(collection, "collect", lambda *_: None)
    return store, policy, source


def candidate(store):
    return operator_plan.snapshot(store.workspace, store.scope["business_id"])[
        "candidates"
    ][0]


def test_discovery_and_research_review_the_same_saved_summary(platform, monkeypatch):
    store, policy, source = platform
    first = "有人在抖音问荷兰猪吃什么。可以先拍一条喂食视频，看看还有哪些问题。"
    revised = "有人想看喂食步骤，也有人问怎么换草。可以先拍一条换草演示。"
    calls = []

    def generate(_store, _policy, day, instruction, data, *, completion=None):
        calls.append(day)
        if day == "2026-12-10":
            return {
                "platforms": [
                    {
                        "source_id": "food",
                        "url": source["url"],
                        "reason": "有人提问",
                        "summary": first,
                        "trial_task": "准备样稿",
                    }
                ]
            }
        assert data["previous_summary"] == first
        if day == "2026-12-11":
            return {
                "findings": [
                    {"type": "实际内容", "source_id": "food", "text": "有人问喂食"}
                ],
                "summary_action": "keep",
                "summary": "不必改写旧文",
            }
        assert data["previous_findings"][0]["text"] == "有人问喂食"
        return {
            "findings": [
                {"type": "用户体验", "source_id": "hay", "text": "有人问怎么换草"}
            ],
            "summary_action": "update",
            "summary": revised,
            "summary_source_ids": ["hay"],
        }

    monkeypatch.setattr(model, "generate", generate)
    operator_research.study(store, policy, "2026-12-10")
    row = candidate(store)
    assert row["summary"] == first
    store.daily_slot = "operator:platform_study:" + row["id"]
    platform_discovery.research(store, policy, "2026-12-11")
    row = candidate(store)
    assert row["summary"] == first and row["summary_updated"] == "2026-12-10"
    assert row["summary_reviewed"] == "2026-12-11"
    store.put(
        "source", {**source, "text": "留言问怎么换草", "day": "2026-12-12"}, "hay"
    )
    platform_discovery.research(store, policy, "2026-12-12")
    row = candidate(store)
    assert row["summary"] == revised and row["summary_updated"] == "2026-12-12"
    assert row["summary_source_ids"] == ["hay"]
    assert row["summary_urls"] == [source["url"]]
    assert row["status"] == "candidate" and row["trial_task"] == "准备样稿"
    assert calls == ["2026-12-10", "2026-12-11", "2026-12-12"]


def test_legacy_platform_gets_summary_and_bad_or_stale_results_cannot_replace_it(
    platform, monkeypatch
):
    store, policy, source = platform
    platform_discovery.discover(
        store,
        "2026-12-10",
        [{"url": source["url"], "source_id": "food", "reason": "有讨论"}],
        [{**source, "id": "food"}],
    )
    row = candidate(store)
    store.daily_slot = "operator:platform_study:" + row["id"]
    summary = "可以先拍喂食日常，看看观众会不会继续提问。"
    response = {
        "findings": [{"type": "实际内容", "source_id": "food", "text": "有人问喂食"}],
        "summary_action": "update",
        "summary": summary,
        "summary_source_ids": ["food"],
    }
    monkeypatch.setattr(model, "generate", lambda *_: response)
    platform_discovery.research(store, policy, "2026-12-11")
    assert candidate(store)["summary"] == summary
    for bad in (
        {"summary_source_ids": ["unrelated"]},
        {"summary": "  "},
        {"summary": "trial_subjects 待定"},
    ):
        invalid = {**response, "summary": "没有依据的新判断", **bad}
        monkeypatch.setattr(model, "generate", lambda *_: invalid)
        platform_discovery.research(store, policy, "2026-12-12")
        row = candidate(store)
        assert row["summary"] == summary and row["summary_reviewed"] == "2026-12-11"

    def concurrent_decision(*_):
        decide(
            store,
            "candidate",
            row["id"],
            {
                "epoch": store.scope["run_epoch"],
                "action": "ignore",
                "revision": row["revision"],
            },
        )
        return {**response, "summary": "这条已经过时了。"}

    monkeypatch.setattr(model, "generate", concurrent_decision)
    with pytest.raises(StageSkipped, match="已变化"):
        platform_discovery.research(store, policy, "2026-12-13")
    assert candidate(store)["summary"] == summary
    assert candidate(store)["status"] == "ignored"


def test_old_platform_gets_one_backfill_and_new_pages_reach_review(
    platform, monkeypatch
):
    from plugins.operations.operator_memory import save

    store, policy, source = platform
    platform_discovery.discover(
        store,
        "2026-12-10",
        [{"url": source["url"], "source_id": "food", "reason": "有讨论"}],
        [{**source, "id": "food"}],
    )
    row = candidate(store)
    row["researched"] = "2026-12-10"
    with store.workspace.connection() as db:
        save(db, store.scope["business_id"], "candidate", row)
    for i in range(10):
        store.put(
            "source", {**source, "title": "抖音", "text": f"抖音旧资料{i}"}, f"old{i}"
        )
    store.put(
        "source",
        {**source, "day": "2026-12-11", "title": "作品", "text": "换草新问题"},
        "fresh",
    )
    store.put(
        "source",
        {**source, "day": "2026-12-11", "text": "不能引用", "revoked": True},
        "revoked",
    )

    def insufficient(_store, _policy, _day, instruction, data):
        ids = {s["id"] for s in data["sources"]}
        assert "fresh" in ids and "revoked" not in ids and len(ids) <= 8
        return {
            "findings": [],
            "summary_action": "insufficient",
            "unknowns": ["受众反馈"],
        }

    monkeypatch.setattr(model, "generate", insufficient)
    _, _, store.daily_slot = platform_discovery.research_slot(store, "2026-12-11")
    platform_discovery.research(store, policy, "2026-12-11")
    assert not candidate(store).get("summary")
    assert platform_discovery.research_slot(store, "2026-12-12") is None
    decide(
        store,
        "candidate",
        row["id"],
        {
            "epoch": store.scope["run_epoch"],
            "action": "research",
            "revision": candidate(store)["revision"],
        },
    )
    assert (
        platform_discovery.research_slot(store, "2026-12-12")[2]
        == "operator:platform_study:" + row["id"]
    )


def test_no_public_evidence_does_not_repeat_a_legacy_backfill(platform, monkeypatch):
    from plugins.operations.operator_memory import save

    store, policy, _ = platform
    row = {
        "id": "old",
        "name": "知乎",
        "platform": "zhihu",
        "url": "https://www.zhihu.com/",
        "revision": 1,
        "topic_id": store.scope["id"],
        "status": "candidate",
        "discovered": "2026-12-09",
        "researched": "2026-12-10",
    }
    with store.workspace.connection() as db:
        save(db, store.scope["business_id"], "candidate", row)
    monkeypatch.setattr(
        model, "generate", lambda *_: pytest.fail("没有可引用资料时不应调用模型")
    )
    day, stage, store.daily_slot = platform_discovery.research_slot(store, "2026-12-11")
    run = store.start_run(day, stage, store.daily_slot, store.policy()[0])
    assert run
    with pytest.raises(StageSkipped, match="未取得可引用"):
        platform_discovery.research(store, policy, day)
    store.finish_run(run, "skipped")
    assert platform_discovery.research_slot(store, "2026-12-12") is None


def test_saved_findings_can_repair_a_missing_summary_without_new_search(
    platform, monkeypatch
):
    from plugins.operations.operator_memory import save

    store, policy, source = platform
    platform_discovery.discover(
        store,
        "2026-12-10",
        [{"url": source["url"], "source_id": "food", "reason": "有讨论"}],
        [{**source, "id": "food"}],
    )
    row = candidate(store)
    row.update(
        researched="2026-12-11",
        summary_attempted="2026-12-11",
        findings=[
            {
                "type": "实际内容",
                "text": "有人问吃什么",
                "url": source["url"],
                "source_id": "food",
                "day": "2026-12-11",
            }
        ],
        unknowns=["还不知道能带来多少咨询"],
    )
    with store.workspace.connection() as db:
        save(db, store.scope["business_id"], "candidate", row)
    monkeypatch.setattr(
        collection, "collect", lambda *_: pytest.fail("补总结不应重新搜索")
    )
    text = "可以先拍喂食日常。已有观众询问吃什么，实际能带来多少咨询还不清楚。"

    def summarize(_store, _policy, _day, instruction, data):
        assert data["observations"][0]["text"] == "有人问吃什么"
        return {"summary": text, "references": [1]}

    monkeypatch.setattr(model, "generate", summarize)
    day, _, store.daily_slot = platform_discovery.research_slot(store, "2026-12-12")
    platform_discovery.research(store, policy, day)
    saved = candidate(store)
    assert saved["summary"] == text and saved["summary_source_ids"] == ["food"]
    assert saved["researched"] == row["researched"]
    assert saved["findings"] == row["findings"] and saved["unknowns"] == row["unknowns"]
    assert platform_discovery.research_slot(store, "2026-12-13") is None


def test_missing_summary_response_gets_one_bounded_repair_with_verified_observations(
    platform, monkeypatch
):
    store, policy, source = platform
    platform_discovery.discover(
        store,
        "2026-12-10",
        [{"url": source["url"], "source_id": "food", "reason": "有讨论"}],
        [{**source, "id": "food"}],
    )
    row = candidate(store)
    store.daily_slot = "operator:platform_study:" + row["id"]
    calls = []

    def generate(_store, _policy, _day, instruction, data):
        calls.append(data)
        if len(calls) == 1:
            return {
                "findings": [
                    {"type": "实际内容", "text": "有喂食讨论", "source_id": "food"},
                    {"type": "实际内容", "text": "无出处", "source_id": "invented"},
                ]
            }
        assert [f["text"] for f in data["observations"]] == ["有喂食讨论"]
        return {"summary": "有人讨论喂食，可以从这个话题开始。", "references": [1]}

    monkeypatch.setattr(model, "generate", generate)
    platform_discovery.research(store, policy, "2026-12-11")
    assert candidate(store)["summary"] == "有人讨论喂食，可以从这个话题开始。"
    assert len(calls) == 2

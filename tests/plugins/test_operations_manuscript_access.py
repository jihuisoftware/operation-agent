"""Writing must be able to read the same evidence as the topic it chooses."""
import json

import pytest

from plugins.operations import content, daily_tasks, topics
from plugins.operations.outcomes import StageSkipped
from tests.plugins.operations_support import editorial_outline, prepare_materials, record_agent_requests
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins.test_operations_content_writer import draft

TOOLS = {"ops_source_search", "ops_source_read", "ops_published"}


def setup_batch(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    rows = [
        {"title": "仅调试", "source_ids": ["debug"]},
        {"title": "混合来源", "source_ids": ["debug", "source"]},
        {"title": "可写题目", "source_ids": ["source"]},
    ]
    # Historical production briefs can still contain references now restricted to debugging.
    store.put("brief", {"day": day, "scope_topic": policy["topic"], "source_ids": ["debug", "source"],
                        "result": {"topics": rows}}, "legacy-brief")
    store.debug_id = "debug:source"
    store.put("source", {"day": day, "scope_topic": policy["topic"], "title": "调试资料", "state": "read",
                         "text": "只在当前调试中可见的原文", "url": "https://example.org/debug"}, "debug")
    prepare_materials(store, policy, day, monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(topics, "generate", lambda *_: {"topics": rows})
        topics.generate_topics(store, policy, day, 1)
    monkeypatch.setattr(content, "check_content", lambda *_: {"pass": True})
    return store, policy, day


def test_live_and_daily_writing_skip_inaccessible_topics_without_changing_selection_indices(tmp_path, monkeypatch):
    store, policy, day = setup_batch(tmp_path, monkeypatch)
    del store.debug_id
    assert topics.catalog(store)["brief_id"] == "legacy-brief"
    assert daily_tasks.choose_topic(store, policy, day)["title"] == "可写题目"
    assert topics.production_topic(store, policy, day)["title"] == "可写题目"
    store.daily_writing = True

    def respond(data):
        if data.get("writing_stage") == "writing_outline":
            assert data["selected_topic"]["title"] == "可写题目"
            assert [r["id"] for r in data["sources"]] == ["source"]
            return editorial_outline(data)
        return draft()

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    assert content.produce_content(store, policy, day, 1)["ready"]
    assert "只在当前调试" not in json.dumps(requests, ensure_ascii=False)
    catalog = topics.catalog(store)
    chosen = topics.select(store, {"version": 1, "brief_id": catalog["brief_id"], "candidate_index": 0})
    assert chosen["title"] == "仅调试"
    with pytest.raises(StageSkipped, match="来源|资料"):
        content.produce_content(store, policy, day, 1)
    assert len(requests) == 2 and topics.catalog(store)["selected"]["id"] == chosen["id"]


def test_debug_read_only_in_own_session_and_last_request_is_for_output(tmp_path, monkeypatch):
    store, policy, day = setup_batch(tmp_path, monkeypatch)
    seen, choices = [], []

    def reply(data):
        seen.append(data)
        if data.get("writing_stage") == "writing_outline":
            return "ops_source_read", {"id": "debug"}
        if len(seen) == 2:
            return "ops_published", {"query": "核对"}
        if len(seen) == 3:
            return editorial_outline(seen[0])
        return {**draft(), "source_ids": ["debug"]}

    record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    assert content.produce_content(store, policy, day, 1)["ready"]
    assert seen[1]["text"] == "只在当前调试中可见的原文"
    assert choices[2] == "none" and choices[3] != "none"
    store.debug_id = "debug:other"
    assert topics.catalog(store)["brief_id"] == "legacy-brief"
    assert topics.production_topic(store, policy, day)["title"] == "可写题目"


def test_manual_title_only_receives_eligible_sources_and_empty_pool_stops_before_model(tmp_path, monkeypatch):
    store, policy, day = setup_batch(tmp_path, monkeypatch)
    del store.debug_id
    topics.select(store, {"version": 1, "title": "自选主题"})
    seen = []

    def respond(data):
        seen.append(data)
        return editorial_outline(data) if data.get("writing_stage") == "writing_outline" else draft()

    record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    assert content.produce_content(store, policy, day, 1)["ready"]
    assert [s["id"] for s in seen[0]["sources"]] == ["source"]
    assert seen[0]["selected_topic"]["title"] == "自选主题"
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='source'")
    with pytest.raises(StageSkipped, match="来源|资料"):
        content.produce_content(store, policy, day, 1)
    assert len(seen) == 2


def test_revocation_during_outline_stops_tool_retries_and_prevents_drafting(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    choices, seen = [], []

    def respond(data):
        seen.append(data)
        if data.get("writing_stage") == "writing_outline":
            with store.connection() as db:
                db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='source'")
            return "ops_source_read", {"id": "source"}
        if "error" in data:
            return editorial_outline(seen[0])
        return draft()

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS, tool_choices=choices)
    with pytest.raises(StageSkipped, match="资料|来源"):
        content.produce_content(store, policy, day, 1)
    assert len(requests) == 2 and choices[-1] == "none"
    assert "error" in seen[1] and "text" not in seen[1]
    assert not store.objects("writing_outline") and not store.objects("content")

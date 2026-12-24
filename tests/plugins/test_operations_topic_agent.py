"""Exercise topic planning with native tool calls and an offline model transport."""
import json

import pytest

from plugins.operations import topic_runs, topics, workflow
from plugins.operations.outcomes import StageSkipped
from tests.plugins.operations_support import prepare_materials, record_agent_requests
from tests.plugins.test_operations_topics import configured, source

TOOLS = {"ops_source_search", "ops_source_read", "ops_published"}


@pytest.fixture
def ready(tmp_path, monkeypatch):
    store, _, day = configured(tmp_path)
    policy = store.policy()[1]
    source(store, day)
    prepare_materials(store, policy, day, monkeypatch)
    monkeypatch.setattr("agent.auxiliary_client.call_llm", lambda **_: pytest.fail("选题必须通过 Agent 会话"))
    return store, policy, day


def test_topic_agent_checks_original_and_published_work_then_reuses_brief(ready, monkeypatch):
    store, policy, day = ready
    article = {"id": "old", "title": "厨房分区", "body": "旧稿介绍了抽屉尺寸"}
    with store.connection() as db:
        db.execute("INSERT INTO actions VALUES (?,?,1,'publish',?,'published',?,'{}',?)",
                   ("old", day, "old", json.dumps({"target": "old", "content": article}), day))
    store.put("content", {"day": day, "title": "未发布", "body": "抽屉私稿"})
    calls = []

    def reply(data):
        calls.append(data)
        if "topic" in data:
            return "ops_source_read", {"id": "source", "query": "原始"}
        if "text" in data:
            return "ops_published", {"query": "抽屉"}
        return {"topics": [
            {"title": "厨房分区", "source_ids": ["source"]},
            {"title": "抽屉收纳步骤", "reason": "补充具体操作", "source_ids": ["source"]},
            {"title": "抽屉收纳步骤 ", "source_ids": ["source"]},
            {"title": "缺少引用"},
            {"title": "旧稿不能充当依据", "source_ids": ["old"]},
        ]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    result = topic_runs.run(store, {"version": 1, "request_id": "first", "force": False})
    assert result["state"] == "completed", result
    assert len(requests) == 3 and "body" not in calls[0]["recent_content"][0]
    assert calls[1]["text"].startswith("原始资料")
    assert [row["text"] for row in calls[2]["articles"]] == [article["body"]]
    assert topics.catalog(store)["candidates"] == [
        {"title": "抽屉收纳步骤", "reason": "补充具体操作", "source_ids": ["source"]}
    ]
    assert "复用" in workflow.topics(store, policy, day, 1)
    assert len(requests) == 3
    assert len(store.snapshot()["actions"]) == 1


def test_retraction_during_planning_prevents_summary_and_brief_writes(ready, monkeypatch):
    store, policy, day = ready

    def reply(data):
        if "topic" in data:
            return "ops_source_search", {"query": "原始资料"}
        assert data["sources"][0]["id"] == "source"
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='source'")
        return {"topics": [{"title": "收纳", "source_ids": ["source"]}],
                "summaries": [{"source_id": "source", "summary": "失效的摘要"}]}

    record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="资料"):
        workflow.topics(store, policy, day, 1)
    assert not store.objects("brief")
    assert store.objects("source")[0]["revoked"] == 1


def test_topic_agent_reserves_last_call_and_refuses_out_of_scope_evidence(ready, monkeypatch):
    store, policy, day = ready
    store.run_options = {"model_calls": 2}
    store.put("source", {"day": day, "text": "未经整理的资料", "title": "另一来源"}, "other")
    choices = []

    def reply(data):
        if "topic" in data:
            return "ops_source_read", {"id": "other"}
        assert "error" in data and "未经整理" not in str(data)
        return {"topics": [{"title": "无依据", "source_ids": ["other"]}]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    with pytest.raises(StageSkipped, match="没有符合主题的选题"):
        workflow.topics(store, policy, day, 1)
    assert len(requests) == 2 and choices[-1] == "none"
    assert not topics.catalog(store)["candidates"]


def test_topic_debug_only_reads_public_sources_from_the_current_debug_run(ready, monkeypatch):
    store, policy, day = ready
    store.debug_id = "debug:current"
    for key, attributes in (("old", {"debug_id": "debug:previous"}), ("private", {"visibility": "private"}),
                            ("current", {})):
        store.put("source", {"day": day, "scope_topic": policy["topic"], "title": key,
                             "text": key + "整理内容", "url": "https://example.org/" + key, **attributes}, key)
    prepare_materials(store, policy, day, monkeypatch)

    def reply(data):
        if "topic" in data:
            assert {row["id"] for row in data["sources"]} == {"source", "current"}
            return "ops_source_read", {"id": "current"}
        assert data["text"] == "current整理内容"
        return {"topics": [{"title": "调试选题", "source_ids": ["current"]}]}

    record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    workflow.topics(store, policy, day, 1)
    assert set(store.objects("brief")[0]["source_ids"]) == {"source", "current"}


def test_scored_topics_rank_by_verified_sum_without_overriding_manual_choice(ready, monkeypatch):
    store, policy, day = ready
    selected = topics.select(store, {"title": "手动题目", "version": 1})
    scores = {"pain": 22, "fit": 24, "novelty": 18, "discovery": 10, "sharing": 13}
    zero = dict.fromkeys(scores, 0)

    def reply(data):
        assert data["operating_day"] == day
        return {"topics": [
            {"title": "缺一项", "source_ids": ["source"], "scores": {"fit": 25}, "score": 100},
            {"title": "低分题", "source_ids": ["source"], "scores": zero, "score": 100},
            {"title": "厨房动线", "source_ids": ["source"], "scores": scores, "score": 1},
            {"title": "同分题", "source_ids": ["source"], "scores": scores},
            {"title": "伪造引用", "source_ids": ["old"], "scores": scores},
        ]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS)
    workflow.topics(store, policy, day, 1)
    data = topics.catalog(store)
    assert [(r["title"], r.get("score")) for r in data["candidates"]] == [
        ("厨房动线", 87), ("同分题", 87), ("低分题", 0), ("缺一项", None)
    ]
    assert data["candidates"][0]["scores"] == scores
    assert sum(d["max"] for d in data["score_dimensions"]) == 100
    assert topics.production_topic(store, policy, day)["id"] == selected["id"]
    assert "复用" in workflow.topics(store, policy, day, 1)
    assert len(requests) == 1
    cached = topics.catalog(store)
    assert cached["candidates"] == data["candidates"]
    picked = topics.select(store, {"version": 1, "brief_id": cached["brief_id"], "candidate_index": 2})
    assert picked["title"] == "低分题" and picked["score"] == 0


def test_invalid_scores_never_override_supported_topics_or_count_as_zero(ready, monkeypatch):
    store, policy, day = ready
    scores = {"pain": 25, "fit": 25, "novelty": 20, "discovery": 15, "sharing": 15}
    invalid = [True, "25", 26, -1, 0.5, None]
    proposals = [{"title": str(i), "source_ids": ["source"], "scores": {**scores, "pain": value}}
                 for i, value in enumerate(invalid)]
    proposals.append({"title": "首选", "source_ids": ["source"], "scores": scores})
    monkeypatch.setattr(topics, "generate", lambda *_: {"topics": proposals})
    workflow.topics(store, policy, day, 1)
    assert topics.production_topic(store, policy, day)["title"] == "首选"
    rows = topics.catalog(store)["candidates"]
    assert rows[0]["score"] == 100
    assert [row["title"] for row in rows[1:]] == list(map(str, range(len(invalid))))
    assert all("score" not in row and "scores" not in row for row in rows[1:])


# Some chat-completions routes return a complete DeepSeek call as the assistant's final text.
READ_CALL = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="ops_source_read">
<｜｜DSML｜｜ parameter name="id" string="true">source</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
</｜｜DSML｜｜ calls>"""


def test_text_tool_request_after_search_returns_to_agent_before_scoring(ready, monkeypatch):
    store, policy, day = ready
    seen, choices = [], []

    def reply(data):
        seen.append(data)
        if "topic" in data:
            return "ops_source_search", {"query": "原始资料"}
        if "sources" in data:
            return READ_CALL
        return {"topics": [{"title": "厨房动线", "source_ids": ["source"],
                            "scores": {"pain": 22, "fit": 24, "novelty": 18, "discovery": 10, "sharing": 13}}]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    workflow.topics(store, policy, day, 1)
    assert len(requests) == 3 and choices[-1] == "none"
    assert seen[-1]["id"] == "source" and seen[-1]["text"].startswith("原始资料")
    assert requests[-1][-2]["tool_calls"][0]["id"] == requests[-1][-1]["tool_call_id"]
    assert topics.catalog(store)["candidates"][0]["score"] == 87
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM events WHERE kind='model_output_error'").fetchone()
        assert db.execute("SELECT json_extract(data,'$.count') FROM events WHERE kind='agent_followups'").fetchone()[0] == 2


@pytest.mark.parametrize(("raw", "limit"), [
    (READ_CALL, 1),
    (READ_CALL.replace("ops_source_read", "ops_collect_search"), 3),
    (READ_CALL.replace("</｜｜DSML｜｜ calls>", '<｜｜DSML｜｜ invoke name="ops_collect_search"></｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>'), 3),
    ("引用的示例 " + READ_CALL, 3),
    (READ_CALL[:-3], 3),
])
def test_ineligible_text_tool_requests_never_trigger_followups(ready, monkeypatch, raw, limit):
    from plugins.operations.model_errors import ModelOutputError

    store, policy, day = ready
    store.run_options = {"model_calls": limit}
    requests = record_agent_requests(monkeypatch, lambda _: raw, expected_tools=TOOLS)
    with pytest.raises(ModelOutputError):
        workflow.topics(store, policy, day, 1)
    assert len(requests) == 1 and not store.objects("brief")


def test_final_text_call_can_only_reuse_current_verified_topics(ready, monkeypatch):
    store, policy, day = ready
    with monkeypatch.context() as initial:
        initial.setattr(topics, "generate", lambda *_: {"topics": [{"title": "已有选题", "source_ids": ["source"]}]})
        workflow.topics(store, policy, day, 1)
    store.run_options = {"model_calls": 1}
    requests = record_agent_requests(monkeypatch, lambda _: READ_CALL, expected_tools=TOOLS)
    result = topics.generate_topics(store, policy, day, 1, force=True)
    assert result["state"] == "needs_attention" and "工具请求" in result["detail"]
    assert result["usable"] == 1 and len(requests) == 1
    assert topics.catalog(store)["candidates"][0]["title"] == "已有选题"


def test_repeated_history_searches_leave_room_for_two_text_source_requests(ready, monkeypatch):
    store, policy, day = ready
    choices, seen = [], []
    body = READ_CALL.split("\n", 1)[1].rsplit("\n", 1)[0]
    second = body.replace("ops_source_read", "ops_source_search").replace('name="id"', 'name="query"').replace(
        ">source<", ">原始资料<")

    def reply(data):
        seen.append(data)
        if len(seen) == 1:
            return [("ops_published", {"query": q}) for q in ("甲", "乙", "丙")]
        if len(seen) == 2:
            return f"<｜｜DSML｜｜ calls>\n{body}\n{second}\n</｜｜DSML｜｜ calls>"
        return {"topics": [{"title": "合理分区", "source_ids": ["source"]}]}

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    workflow.topics(store, policy, day, 1)
    assert len(requests) == 3 and choices[-1] == "none"
    assert len(requests[-1][-3]["tool_calls"]) == 2
    assert all("原始资料" in row["content"] for row in requests[-1][-2:])


def test_topic_planning_retries_only_once_without_tools_after_last_dsml_response(ready, monkeypatch):
    store, policy, day = ready
    from plugins.operations.model_errors import ModelOutputError
    choices = []
    def reply(data):
        if "topic" in data:
            return "ops_source_search", {"query": "原始资料"}
        return READ_CALL

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    with pytest.raises(ModelOutputError):
        workflow.topics(store, policy, day, 1)
    assert len(requests) == 4 and choices[-2:] == ["none", "none"]
    assert not store.objects("brief")


def test_final_only_followup_keeps_evidence_and_saves_grounded_result(ready, monkeypatch):
    store, policy, day = ready
    choices = []

    def reply(data):
        if "topic" in data:
            return "ops_source_search", {"query": "原始资料"}
        if "final_instruction" in data:
            return {"topics": [{"title": "厨房动线", "source_ids": ["source"]}]}
        return READ_CALL

    requests = record_agent_requests(monkeypatch, reply, expected_tools=TOOLS, tool_choices=choices)
    workflow.topics(store, policy, day, 1)
    assert len(requests) == 4 and choices[-2:] == ["none", "none"]
    assert requests[-1][:len(requests[0])] == requests[0]
    assert topics.catalog(store)["candidates"][0]["title"] == "厨房动线"

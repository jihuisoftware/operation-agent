"""Actual collection sessions with a local model transport and synthetic public pages."""
import json
from types import SimpleNamespace

import pytest

from plugins.operations import outcomes, workflow
from plugins.operations.policy import local_day
from plugins.operations.store import Store
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_collection import setup


def scenario(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store, policy, web = setup(tmp_path, monkeypatch, quota=5)
    policy.update(sources=[], keywords=["厨房", "衣柜"])
    store.configure(policy, 1)
    queries, reads = [], []

    def search(query, limit):
        queries.append(query)
        return json.dumps({"data": {"web": [
            {"title": f"收纳实测 {len(queries)}-{i}", "url": f"https://example.org/{len(queries)}/{i}?key=secret",
             "description": "小空间实测。"} for i in range(limit)]}})

    async def extract(urls, **kwargs):
        reads.extend(urls)
        if len(reads) == 1:
            return '{"error":"HTTP 404"}'
        return '{"results":[{"content":"收纳方法的可用正文"}]}'

    monkeypatch.setattr(web, "web_search_tool", search)
    monkeypatch.setattr(web, "web_extract_tool", extract)
    return store, policy, local_day(policy), queries, reads


def test_agent_selects_only_rated_hits_and_uses_an_alternate_without_a_new_model_call(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        assert "secret" not in str(data)
        assert 3 <= len(data["items"]) <= 15
        return {"plan": "比较厨房收纳", "scores": [[2, 94], [1, 43], [3, 86], [999, 100]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    result = workflow.research(store, policy, day, 2)
    assert len(requests) == 2 and "厨房" in queries[0]
    assert len(reads) == 2 and result["failed"] == result["new"] == 1
    assert result["not_attempted"] > 0
    assert outcomes.describe("research", result)[0] == "completed"
    assert "部分失败" in result["detail"] and "比较厨房收纳" in result["detail"]
    assert store.objects("source")[0]["url"] == reads[1]
    workflow.research(Store(store.path), policy, day, 2)
    assert len(requests) == 2 and len(reads) == 2


def test_topic_guard_reserves_last_request_for_scores_without_changing_the_tool_prefix(tmp_path, monkeypatch):
    from plugins.operations.collection_settings import save_guard
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    save_guard(store, {"limit": 2, "revision": 0})
    choices = []

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        assert data["remaining"] == 0
        return {"plan": "一次检索后评分", "scores": [[1, 98], [2, 87]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"}, tool_choices=choices)
    result = workflow.research(store, policy, day, 2)
    assert choices[-1] == "none" and requests[1][:len(requests[0])] == requests[0]
    assert result["agent_calls"] == result["agent_call_limit"] == len(requests) == 2
    assert result["agent_rounds"] == 1 and result["qualified"] == len(reads) == 2
    assert len(queries) <= 6
    assert workflow.research(Store(store.path), policy, day, 2)["plan_reused"]
    assert len(requests) == 2


def test_zero_limit_skips_only_the_model_without_consuming_a_reservation(tmp_path, monkeypatch):
    from plugins.operations.collection_settings import save_guard
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 2}
    save_guard(store, {"limit": 0, "revision": 0})
    requests = record_agent_requests(monkeypatch, lambda _: {})
    result = workflow.research(store, policy, day, 2)
    assert not requests and not result["agent_calls"] and result["agent_call_limit"] == 0
    assert "常规采集" in result["detail"] and len(reads) == 2 and queries
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM model_budget_usage").fetchone()


def test_raising_the_limit_does_not_expand_an_ongoing_collection_session(tmp_path, monkeypatch):
    from plugins.operations.collection_settings import save_guard
    store, policy, day, _, _ = scenario(tmp_path, monkeypatch)
    save_guard(store, {"limit": 2, "revision": 0})
    choices = []

    def respond(data):
        if "topic" in data:
            save_guard(store, {"limit": None, "revision": 1})
            return "ops_collect_search", {"index": 1}
        return {"plan": "保留本轮上限", "scores": [[1, 60]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"}, tool_choices=choices)
    result = workflow.research(store, policy, day, 2)
    assert result["agent_call_limit"] == len(requests) == 2
    assert choices[-1] == "none" and not result["attempted"]


@pytest.mark.parametrize("lower", [False, True])
def test_hard_stop_even_if_provider_ignores_scoring_or_limit_drops_during_request(tmp_path, monkeypatch, lower):
    from plugins.operations.collection_settings import save_guard
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    save_guard(store, {"limit": 3 if lower else 2, "revision": 0})
    choices = []

    def respond(data):
        if lower and "topic" in data:
            save_guard(store, {"limit": 0, "revision": 1})
        return "ops_collect_search", {"index": 1}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"}, tool_choices=choices)
    result = workflow.research(store, policy, day, 2)
    assert len(requests) == result["agent_calls"] == (1 if lower else 2)
    assert not reads and "请求上限" in result["detail"]
    assert result["agent_call_limit"] == (0 if lower else 2)
    assert not result.get("plan") and result["agent_rounds"] <= 1
    assert not lower or not queries
    from plugins.operations.run_scope import daily_activity
    with store.connection() as db:
        assert daily_activity(db, day)["roles"] == {"research": len(requests)}
    if not lower:
        assert choices[-1] == "none"


def test_seventy_is_inclusive_and_missing_scores_stay_unknown(tmp_path, monkeypatch):
    store, policy, day, _, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 1}

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        return {"plan": "补充实测线索", "scores": [[1, 70], [2, 69], [3, 85], [4, 0]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    first = workflow.research(store, policy, day, 2)
    assert first["qualified"] == 2 and first["attempted"] == 1
    assert first["scored"] == 4 and first["evaluated"] == 15
    saved = store.objects("collection_strategy")[0]
    assert sorted(value[0] for value in saved["scores"].values()) == [0, 69, 70, 85]
    second = workflow.research(store, policy, day, 2)
    assert second["plan_reused"] and second["succeeded"] == 1
    assert len(reads) == len(requests) == 2


def test_new_rubric_replaces_old_zero_scores_but_preserves_url_cooldown(tmp_path, monkeypatch):
    from plugins.operations import collection_agent

    store, policy, day, _, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 1}

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        return {"plan": "整理方法", "scores": [[1, 85]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    workflow.research(store, policy, day, 2)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.rubric') WHERE kind='collection_strategy'")
        db.execute("UPDATE objects SET data=json_set(data,'$.expires',0) WHERE kind='collection_strategy_lease'")
    second = workflow.research(store, policy, day, 2)
    assert len(requests) == 4 and not second.get("plan_reused")
    assert second["succeeded"] == 1 and len(set(reads)) == 2
    assert collection_agent.digest(reads[0]) in store.objects("collection_strategy")[0]["cooldown"]


def test_agent_stops_after_two_poor_batches_and_reuses_the_decision(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    sizes = []

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        sizes.append(len(data["items"]))
        if len(sizes) == 1:
            return "ops_collect_search", {"index": 2}
        return {"plan": "缺少可信来源", "scores": [[1, 55], [16, 69]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    for current in (store, Store(store.path)):
        result = workflow.research(current, policy, day, 2)
        assert outcomes.describe("research", result)[0] == "skipped"
    assert len(requests) == 3 and sizes == [15, 15]
    assert 1 <= len(queries) <= 12 and len(queries) == len(set(queries))
    assert not reads


def test_unsuccessful_scoring_prevents_immediate_restart(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    requests = record_agent_requests(monkeypatch, lambda data: {}, expected_tools={"ops_collect_search"})
    store.run_options = {"read_limit": 1, "query_limit": 1}
    workflow.research(store, policy, day, 2)
    assert "不重复启动" in workflow.research(Store(store.path), policy, day, 2)["reason"]
    assert len(requests) == len(queries) == len(reads) == 1


def test_empty_allocation_and_missing_model_never_call_the_model(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    requests = record_agent_requests(monkeypatch, lambda data: {}, expected_tools={"ops_collect_search"})
    store.run_options = {"read_limit": 0}
    assert workflow.research(store, policy, day, 2)["attempted"] == 0
    assert not queries
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", dict)
    store.run_options = {"read_limit": 1, "query_limit": 1}
    failed = workflow.research(store, policy, day, 2)
    assert len(queries) == len(reads) == 1 and not requests
    assert outcomes.describe("research", failed)[0] == "needs_attention"


def test_parallel_searches_force_scoring_on_the_next_request(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    choices = []

    def respond(data):
        if "topic" in data:
            return [("ops_collect_search", {"index": i}) for i in (1, 2)]
        if choices[-1] != "none":
            return "ops_collect_search", {"index": 0}
        return {"plan": "两轮后统一评分", "scores": [[1, 95], [16, 85]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"},
                                     tool_choices=choices)
    result = workflow.research(store, policy, day, 2)
    assert result["agent_rounds"] == 2 and len(requests) == 2
    assert result["qualified"] == 2 and result["succeeded"] == 1
    assert len(reads) == 2 and len(queries) <= 12


def test_only_research_can_run_with_exhausted_model_quotas(tmp_path, monkeypatch):
    from plugins.operations.model_budget_ledger import TokenBudgetReached

    store, policy, day, _, reads = scenario(tmp_path, monkeypatch)
    policy.update(model_tokens=0)
    store.configure(policy, 2)
    store.run_options = {"model_calls": 0}
    choices = []

    def respond(data):
        if choices[-1] == "none":
            return {"plan": "仅评估已有候选", "scores": [[1, 85], [2, 78]]}
        return "ops_collect_search", {"index": 1}

    record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"}, tool_choices=choices)
    run = store.start_run(day, "research", "test", 3)
    result = workflow.research(store, policy, day, 3)
    store.finish_run(run, "completed")
    assert result["agent_calls"] == 3 and result["agent_rounds"] == 2
    assert result["qualified"] == 2 and len(reads) == 2
    from plugins.operations.overview import overview
    view = overview(store)
    assert view["counts"]["model_calls"] == 3
    assert view["model_activity"] == {"roles": {"research": 3}, "followups": 2, "exempt": 3}
    from plugins.operations.task_consumption import by_role
    item, = by_role(store, day)["items"]
    assert item["role"] == "research" and item["tokens"] == 90 and item["unpriced"]
    with store.connection() as db:
        events = [json.loads(row[0]) for row in db.execute(
            "SELECT data FROM events WHERE kind IN ('model_call','agent_followups','usage') ORDER BY id")]
        assert len(events) == 3 and len({event["budget_id"] for event in events}) == 1
        assert {event["run_id"] for event in events} == {run}
        assert {event["role"] for event in events} == {"research"}
        row = db.execute("SELECT exempt,tokens FROM model_budget_usage").fetchone()
        assert row["exempt"] and row["tokens"] > 0
    with pytest.raises(TokenBudgetReached):
        store.start_run(day, "organize", "test", 3)


def test_invalid_scoring_reuses_discovery_without_new_queries(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 2}
    searched = []

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        searched.extend(queries)
        return {"scores": [[999, 90]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    result = workflow.research(store, policy, day, 2)
    assert len(requests) == 2 and queries == searched
    assert "常规采集" in result["detail"] and result["succeeded"] == 1
    assert len(reads) == 2
    assert all("scores" not in entry and "plan" not in entry for entry in store.objects("collection_strategy"))


@pytest.mark.parametrize("calls,usage", [(2, 32_000), (6, 100)])
def test_large_context_and_followups_can_finish_scoring(tmp_path, monkeypatch, calls, usage):
    from plugins.operations import writing_agent

    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 2, "query_limit": 1}
    record_agent_requests(monkeypatch, lambda data: {})

    def create(system, max_tokens, timeout, access):
        assert max_tokens is None

        def send(request):
            agent.session_total_tokens += usage
            return SimpleNamespace(usage=SimpleNamespace(total_tokens=usage))

        def run(message, **kwargs):
            for i in range(min(calls, agent.max_iterations)):
                agent._interruptible_api_call({})
                agent._api_call_count = i + 1
                if not i:
                    access.dispatch("ops_collect_search", {"index": 1})
            return {"api_calls": agent._api_call_count, "final_response": json.dumps({
                "plan": "筛选可靠资料", "scores": [[1, 98], [2, 85]],
            })}

        agent = SimpleNamespace(_interruptible_api_call=send, run_conversation=run, session_total_tokens=0,
                                close=lambda: None, interrupt=lambda **kwargs: None)
        return agent

    monkeypatch.setattr(writing_agent, "_create", create)
    result = workflow.research(store, policy, day, 2)
    assert result["agent_calls"] == calls and result["qualified"] == 2
    assert len(queries) == 1 and result["reserved_tokens"] == calls * usage
    assert len(reads) == 2 and result["succeeded"] == 1


def test_repeated_tool_calls_fall_back_when_provider_ignores_scoring_mode(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 2}
    requests = record_agent_requests(monkeypatch, lambda data: ("ops_collect_search", {"index": 1}),
                                     expected_tools={"ops_collect_search"})
    result = workflow.research(store, policy, day, 2)
    assert len(requests) == 3 and result["agent_rounds"] == 2
    assert len(queries) == len(set(queries)) <= 12 and len(reads) == 2
    assert "常规采集" in result["detail"] and result["succeeded"] == 1


def test_expired_collection_never_searches_or_reads(tmp_path, monkeypatch):
    from plugins.operations import collection_agent

    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    requests = record_agent_requests(monkeypatch, lambda data: {}, expected_tools={"ops_collect_search"})
    monkeypatch.setattr(collection_agent, "SECONDS", 0)
    result = workflow.research(store, policy, day, 2)
    assert "时限" in result["reason"]
    assert not requests and not queries and not reads


def test_plan_reuse_respects_changed_topic_and_read_allocation(tmp_path, monkeypatch):
    store, policy, day, queries, reads = scenario(tmp_path, monkeypatch)
    store.run_options = {"read_limit": 1, "query_limit": 1}

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 0, "english": "unrelated"}
        return {"plan": "查找可靠资料", "scores": [[1, 95], [2, 91], [3, 80]]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    first = workflow.research(store, policy, day, 2)
    assert first["attempted"] == first["failed"] == 1
    second = workflow.research(store, policy, day, 2)
    assert second["plan_reused"] and second["succeeded"] == 1
    assert len(requests) == 2 and len(set(reads)) == 2
    assert queries == [policy["topic"]]
    policy.update(topic="旅行建议", keywords=["徒步"])
    store.configure(policy, 2)
    third = workflow.research(store, policy, day, 3)
    assert not third.get("plan_reused") and len(requests) == 4
    assert queries[-1] == "旅行建议"

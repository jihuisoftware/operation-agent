"""Industry evidence stays in its authorized conversation and cache scope."""
import json
from unittest.mock import Mock

import pytest

from plugins.operations import analytics, business_store, industry, writing_agent
from tests.plugins.operations_support import industry_response
from tests.plugins.test_operations_analysis import import_csv
from tests.plugins.test_operations_incremental_cache import configured


def record_agents(monkeypatch, reply):
    agents = []

    def create(system, max_tokens, timeout, access):
        agent = Mock(history=[], turns=[], session_total_tokens=0)
        agents.append(agent)

        def run(message, *, usage_context, conversation_history=None):
            assert (conversation_history or []) == agent.history
            assert not agent.close.called
            data = json.loads(message)
            agent.turns.append((data, usage_context["task_id"]))
            result = reply(data, len(agents))
            answer = json.dumps(result, ensure_ascii=False)
            agent.session_total_tokens += 12
            agent.history = [*agent.history, {"role": "user", "content": message},
                             {"role": "assistant", "content": answer}]
            return {"completed": True, "messages": agent.history, "final_response": answer}

        agent.run_conversation.side_effect = run
        return agent

    monkeypatch.setattr(writing_agent, "_create", create)
    monkeypatch.setattr("agent.auxiliary_client.call_llm", lambda **_: pytest.fail("行业分析应通过 Agent 执行"))
    return agents


def compare(data, _number):
    result = industry_response(data)
    if data["visibility"] == "internal":
        result["findings"][0]["text"] = "内部经营结论"
    if data.get("prior_findings"):
        previous = data["prior_findings"][0]["evidence_ids"]
        result["comparisons"] = [{**result["findings"][0], "title": "两批需求存在差异",
                                  "evidence_ids": previous + [data["evidence"][0]["id"]]}]
    return result


def test_separate_conversations_compare_only_verified_evidence_and_reuse(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch, count=21)
    body, _ = import_csv(store, f"日期,销售额\n{day},123456\n", dedupe=False)
    business_store.confirm(store, body)
    analytics.analyze(store, policy, day, 1)
    agents = record_agents(monkeypatch, compare)
    store.flow_inputs = [{"message": "工作流内部资料"}]
    monkeypatch.setattr("plugins.operations.operator_research.memory_input",
                        lambda *args: {**args[-1], "business_experience": ["内部经验"]})
    industry.analyze(store, policy, day, 1)
    public, internal = agents
    assert [len(a.turns) for a in agents] == [2, 1]
    assert public.turns[0][0]["sample_context"]["current"]["effective"] == 21
    assert "sample_context" not in public.turns[1][0] and "sample_context" not in internal.turns[0][0]
    assert "123456" not in str(public.history) and "123456" in str(internal.history)
    assert "工作流内部资料" not in str(public.history) and "内部经验" not in str(public.history)
    assert "source-" not in str(internal.history)
    assert not internal.turns[0][0].get("prior_findings")
    for agent in agents:
        agent.close.assert_called_once_with()
    tasks = {task for a in agents for _, task in a.turns}
    assert len(tasks) == 3
    with store.connection() as db:
        charges = dict(db.execute("SELECT id, tokens FROM model_budget_usage"))
    assert [charges[t] for t in tasks] == [12] * 3
    for _ in range(2):
        context = industry.production_context(store, policy, day)
        assert "内部经营结论" not in str(context)
        comparison, = [f for f in context["findings"] if f["title"] == "两批需求存在差异"]
        assert len(set(comparison["evidence_ids"])) == 2
        industry.analyze(store, policy, day, 1)
    assert len(agents) == 2
    report = store.objects("industry_report")[0]
    assert report["model_calls"] == 0 and report["reused"] == 22 and not report["pending"]
    assert "1 条结论对比了不同批次的证据" in report["detail"]


def test_invalid_turn_is_discarded_and_resume_uses_only_verified_findings(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch, count=41)
    analytics.analyze(store, policy, day, 1)

    def reply(data, number):
        if number == 1 and data.get("prior_findings"):
            return {"findings": [], "comparisons": [{**industry_response(data)["findings"][0],
                                                      "evidence_ids": ["非法引用", data["evidence"][0]["id"]]}]}
        return compare(data, number)

    agents = record_agents(monkeypatch, reply)
    industry.analyze(store, policy, day, 1)
    report = store.objects("industry_report")[0]
    assert report["pending"] == 20 and report["errors"]
    assert [len(a.turns) for a in agents] == [2, 1]
    assert "非法引用" not in str(agents[1].history) and "非法引用" not in str(report["findings"])
    industry.analyze(store, policy, day, 1)
    resumed = store.objects("industry_report")[0]
    assert resumed["reused"] == 21 and resumed["model_calls"] == 1 and resumed["pending"] == 0
    assert len(agents[2].turns[0][0]["prior_findings"]) == 2
    for agent in agents:
        agent.close.assert_called_once_with()


def test_document_comparison_survives_day_change_but_not_withdrawn_evidence(tmp_path, monkeypatch):
    from plugins.operations.collection_ledger import save

    store, policy, day = configured(tmp_path, monkeypatch, count=21)
    agents = record_agents(monkeypatch, compare)
    for date in (day, "2026-11-05"):
        analytics.analyze(store, policy, date, 1)
        industry.analyze(store, policy, date, 1)
        report = store.objects("industry_report")[0]
        comparison, = [row for row in report["findings"] if row["analysis_origin"] == "comparison"]
    assert len(agents) == 1 and report["model_calls"] == 0
    withdrawn = comparison["evidence_ids"][-1]
    source = next(row for row in store.objects("source") if row["id"] == withdrawn)
    save(store, "source", withdrawn, {**source, "day": "2026-10-01"})
    analytics.analyze(store, policy, day, 1)
    industry.analyze(store, policy, day, 1)
    report = store.objects("industry_report")[0]
    assert report["reused"] == 20 and not report["model_calls"]
    assert not any(row["analysis_origin"] == "comparison" for row in report["findings"])


def test_real_agent_loop_switches_from_public_documents_to_metrics_then_resets(tmp_path, monkeypatch):
    from tests.plugins.operations_support import record_agent_requests

    store, policy, day = configured(tmp_path, monkeypatch, count=1)
    body, _ = import_csv(store, f"日期,销售额,销量\n{day},7654321,678912\n", dedupe=False, public_metrics=["revenue"])
    business_store.confirm(store, body)
    analytics.analyze(store, policy, day, 1)
    def expected(messages):
        tools = {"ops_source_search", "ops_industry_history"}
        if json.loads(messages[-1]["content"])["visibility"] == "public":
            tools.add("ops_source_read")
            if policy["modules"]["research"] and policy["keywords"]:
                tools.add("ops_verify_public")
        return tools

    requests = record_agent_requests(monkeypatch, lambda data: compare(data, 0), expected_tools=expected)
    industry.analyze(store, policy, day, 1)
    documents, metrics, private = requests
    assert metrics[:len(documents)] == documents
    assert [message["role"] for message in metrics[len(documents):]] == ["assistant", "user"]
    assert "7654321" in str(metrics) and "678912" not in str(metrics)
    assert "678912" in str(private) and "7654321" not in str(private) and "source-000" not in str(private)
    assert sum(m["role"] == "user" for m in private) == 1
    assert store.objects("industry_report")[0]["pending"] == 0

"""Run the specialized Hermes agents with an offline transport and audit only their public contract."""
import json
from contextlib import closing
from functools import partial

import pytest

from plugins.operations import content, model, run_receipts, workflow, writing_agent
from plugins.operations.agent_tools import AgentTools
from plugins.operations.model_errors import ModelOutputError
from tests.plugins.operations_support import editorial_outline, record_agent_requests
from tests.plugins.test_operations_collection_agent import scenario
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins.test_operations_content_writer import draft
from tests.plugins import test_operations_plan_undo as decisions

plan = decisions.plan

TOOLS = {"ops_source_read", "ops_source_search", "ops_published"}


def test_real_manuscript_keeps_history_and_counts_denials_without_disclosing_queries(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    monkeypatch.setattr(content, "check_content", lambda *_: {"pass": True, "reason": "通过"})
    run = store.start_run(day, "content", "manual:a", 1)
    seen = []

    def respond(data):
        seen.append(data)
        if len(seen) == 1:
            return "ops_source_read", {"id": "forbidden-user-material"}
        if len(seen) == 2:
            assert "error" in data
            return "ops_source_read", {"id": "source"}
        if len(seen) == 3:
            return editorial_outline(seen[0])
        return draft()

    sent = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    assert content.produce_content(store, policy, day, 1)["ready"]
    store.finish_run(run, "completed")
    assert len(sent) == 4 and sent[-1][:len(sent[2])] == sent[2]
    record = run_receipts.read(store, run)["run"]
    outline, body = record["turns"]
    assert [row["phase"] for row in record["turns"]] == ["writing_outline", "writing_draft"]
    assert [row["session"] for row in record["turns"]] == [1, 1]
    assert [row["number"] for row in record["turns"]] == [1, 2]
    assert outline["usage"]["tokens"] == 90 and body["usage"]["tokens"] == 30
    assert outline["usage"]["followups"] == 2 and not body["usage"]["followups"]
    assert sum(r["usage"]["tokens"] for r in record["turns"]) == 120
    assert all(row["outcome"] == "structured" and row["role"] == "content" and row["input_chars"] > 0
               and row["output_fields"] > 0 for row in record["turns"])
    tools = {tool["name"]: tool for tool in outline["tools"]}
    assert set(tools) == TOOLS
    assert tools["ops_source_read"]["calls"] == 2 and tools["ops_source_read"]["issues"] == 1
    assert not any(tool["calls"] for tool in body["tools"])
    with store.connection() as db:
        evidence = [json.loads(row[0]) for row in db.execute("SELECT data FROM events WHERE kind='agent_turn'")]
    assert len(evidence) == 2
    for secret in ("forbidden-user-material", "Skill Space", "工程实践", "核对来源", "ops-"):
        assert secret not in str(record) and secret not in str(evidence)


def test_collection_receipt_preserves_exemption_and_shares_a_single_reservation(tmp_path, monkeypatch):
    store, policy, day, _, _ = scenario(tmp_path, monkeypatch)
    run = store.start_run(day, "research", "manual:batch", 2)

    def respond(data):
        if "topic" in data:
            return "ops_collect_search", {"index": 1}
        return {"plan": "比较厨房收纳", "scores": [[2, 94], [1, 43], [3, 86]]}

    sent = record_agent_requests(monkeypatch, respond, expected_tools={"ops_collect_search"})
    workflow.research(store, policy, day, 2)
    store.finish_run(run, "completed")
    record = run_receipts.read(store, run)
    turn, = record["run"]["turns"]
    assert turn["role"] == "research" and turn["outcome"] == "structured"
    assert turn["usage"]["requests"] == turn["usage"]["exempt"] == len(sent) == 2
    assert turn["usage"]["tokens"] == record["total"]["tokens"] == 60
    assert turn["tools"] == [{"name": "ops_collect_search", "calls": 1, "issues": 0}]
    assert "secret" not in str(record)


def test_output_failure_single_turn_and_new_session_have_independent_receipts(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    run = store.start_run(day, "topics", "manual:batch", 1)
    results = iter(["bad-json-private", {"topics": []}])
    record_agent_requests(monkeypatch, lambda _: next(results), expected_tools=TOOLS)
    with closing(writing_agent.TextSession(AgentTools(store, policy, day, "topics"))) as session:
        with pytest.raises(ModelOutputError):
            model.generate(store, policy, day, "一", {"private": "private-argument"}, completion=session)
    access = AgentTools(store, policy, day, "topics")
    model.generate(store, policy, day, "二", {}, completion=partial(writing_agent.complete, access=access))
    store.finish_run(run, "needs_attention")
    receipt = run_receipts.read(store, run)
    first, second = receipt["run"]["turns"]
    assert [first["session"], second["session"]] == [1, 2]
    assert [first["outcome"], second["outcome"]] == ["invalid_output", "structured"]
    assert first["usage"]["tokens"] == second["usage"]["tokens"] == 30
    assert first["output_fields"] is None and second["output_fields"] == 1
    assert not any(v in str(receipt) for v in ("bad-json-private", "private-argument", access.scope))


def test_manual_pipeline_keeps_the_real_agent_and_auxiliary_calls_with_their_own_stage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from datetime import datetime, UTC
    from plugins.operations import runtime
    from plugins.operations.store import Store
    from tests.plugins.operations_support import install_test_designer, organized_response

    _, policy, day, _, _ = scenario(tmp_path, monkeypatch)
    store = Store()
    install_test_designer(monkeypatch)
    policy.update(image_mode="basic")
    policy["modules"].update(organize=True, topics=True, content=True, report=True)
    store.configure(policy, 0)
    selected = []
    attempts = []

    def auxiliary(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        if data.get("task") == "organize_sources":
            result = organized_response(data)
        elif "content" in data:
            result = {"pass": True, "reason": "已检查样本"}
        else:
            pytest.fail("unexpected auxiliary request")
        return SimpleNamespace(usage={"total_tokens": 17, "currency": "CNY", "cost": 0.05},
                               choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

    def respond(data):
        if data.get("writing_stage") == "writing_outline":
            attempts.append(data)
            assert selected[0] in [s["id"] for s in data["sources"]]
            return {"points": "malformed-private"} if len(attempts) == 1 else editorial_outline(data)
        if data.get("writing_stage") == "writing_draft":
            return {**draft(), "title": "厨房收纳的办法", "source_ids": selected}
        if "recent_content" in data:
            selected.append(data["sources"][0]["id"])
            return {"topics": [{"title": "厨房收纳的办法", "reason": "按资料核实", "source_ids": selected}]}
        if "items" in data:
            return {"plan":"核实收纳来源", "scores":[[2,95],[3,86]]}
        return "ops_collect_search", {"index":1}

    monkeypatch.setattr("agent.auxiliary_client.call_llm", auxiliary)
    sent = record_agent_requests(monkeypatch, respond,
        expected_tools=lambda _: TOOLS if selected or len(sent) >= 2 else {"ops_collect_search"})
    now = datetime.now(UTC)
    runtime.tick(store, now, request_id="compare_chain")
    with store.connection() as db:
        rows = db.execute("SELECT id,stage,state,detail FROM runs WHERE slot='manual:compare_chain'").fetchall()
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert all(row["state"] == "completed" for row in rows), [tuple(row) for row in rows]
    cards = {r["stage"]:run_receipts.read(store,r["id"]) for r in rows}
    assert set(cards) == {"research","organize","topics","content","report"}
    assert all(c["day"] == day and c["group"] == "manual" and c["version"] == 1 for c in cards.values())
    assert cards["report"]["run"]["usage"] is None
    assert cards["research"]["run"]["usage"]["exempt"] == 2
    assert cards["organize"]["run"]["roles"][0]["role"] == "other"
    assert cards["topics"]["run"]["turns"][0]["role"] == "topics"
    assert cards["research"]["run"]["output"]["counts"]["new"] == 1
    assert cards["organize"]["run"]["output"]["counts"]["usable"] == 1
    assert cards["topics"]["run"]["output"]["counts"]["candidates"] == 1
    assert cards["content"]["run"]["output"]["counts"]["generated"] == 1
    writing = cards["content"]["run"]["turns"]
    assert [turn["phase"] for turn in writing] == ["writing_outline", "writing_outline", "writing_draft"]
    assert [turn["session"] for turn in writing] == [1, 1, 1]
    assert sent[-1][:len(sent[-2])] == sent[-2]
    anchor = cards["content"]
    assert sum(r["run"]["usage"]["tokens"] for r in cards.values() if r["run"]["usage"]) == anchor["total"]["tokens"]
    assert store.objects("content")[0]["source_ids"] == selected
    assert "secret" not in json.dumps(cards)
    runtime.tick(store, now, request_id="compare_chain")
    assert run_receipts.read(store, anchor["run"]["id"]) == anchor and len(sent) == 6
    assert [turn["outcome"] for turn in writing] == ["invalid_fields", "structured", "structured"]
    assert "malformed-private" not in json.dumps(cards)


def test_decision_session_records_the_actual_single_request_limit(plan, monkeypatch):
    from plugins.operations import operator_research

    store, day, _ = plan
    store.run_options = {"model_calls": 1}
    run = store.start_run(day, "study", "operator:study", store.policy()[0])
    tools = {"ops_source_search", "ops_source_read", "ops_plan_feedback", "ops_metric_compare"}
    choices = []
    calls = record_agent_requests(monkeypatch, lambda _: {"plan": []}, expected_tools=tools, tool_choices=choices)
    operator_research.study(store, store.policy()[1], day)
    store.finish_run(run, "completed")
    assert len(calls) == 1 and choices == ["none"]
    result = run_receipts.read(store, run)
    only, = result["run"]["turns"]
    assert only["role"] == "decision" and only["tool_limit"] == 0
    assert {row["name"] for row in only["tools"]} == tools
    assert not any(item["calls"] for item in only["tools"])
    assert result["run"]["usage"]["tokens"] == 30


def test_missing_snapshot_never_replays_an_already_billed_turn(tmp_path, monkeypatch):
    import sqlite3

    store, policy, day = configured(tmp_path, monkeypatch)
    run = store.start_run(day, "topics", "manual:private", 1)
    requests = record_agent_requests(monkeypatch, lambda _: {"topics": []}, expected_tools=TOOLS)
    event = store.event

    def lose_receipt(kind, data):
        if kind == "agent_turn":
            raise sqlite3.OperationalError("offline")
        event(kind, data)

    monkeypatch.setattr(store, "event", lose_receipt)
    with closing(writing_agent.TextSession(AgentTools(store, policy, day, "topics"))) as session:
        assert model.generate(store, policy, day, "核对", {}, completion=session) == {"topics": []}
    store.finish_run(run, "completed")
    report = run_receipts.read(store, run)["run"]
    assert report["missing_turns"] == 1 and not report["turns"]
    assert report["usage"]["tokens"] == 30 and len(requests) == 1

"""Run both daily decision paths with real scoped tools and an offline model transport."""
import pytest

from plugins.operations import operator_research, service
from plugins.operations.outcomes import StageSkipped
from tests.plugins import test_operations_plan_undo as support
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_metric_windows import metric
from tests.plugins.test_operations_plan_limits import source

plan = support.plan
TOOLS = {"ops_source_search", "ops_source_read", "ops_plan_feedback", "ops_metric_compare"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr("agent.auxiliary_client.call_llm", lambda **_: pytest.fail("不应绕过决策会话"))


def test_study_checks_source_and_feedback_before_proposing_review(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    assert support.adjust(store, day, "analytics") == 1
    support.undo(store, support.cards(store)["analytics"])
    task = support.cards(store)["topics"]
    observed = []

    def respond(data):
        observed.append(data)
        if "tasks" in data:
            return "ops_source_read", {"id": "one", "query": "豆种"}
        if "text" in data:
            return "ops_plan_feedback", {"id": task["id"]}
        return {"plan": [{"id": task["id"], "instruction": "保证明天供货", "reason": "读者关心豆种",
                          "evidence_ids": ["one"], "requires_review": False}]}

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    operator_research.study(store, store.policy()[1], day)
    assert len(requests) == 3 and observed[1]["text"] == "读者询问豆种"
    assert observed[2]["stage"] == "topics" and observed[2]["feedback"]["total"] == 0
    updated = support.cards(store)["topics"]
    assert updated["status"] == "review" and updated["basis"] == ["资料 · 咨询"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()
        assert db.execute("SELECT json_extract(data,'$.count') FROM events WHERE kind='agent_followups' "
                          "AND json_extract(data,'$.role')='decision'").fetchone()[0] == 2


def test_replan_checks_only_comparable_visible_metrics_and_refuses_unknown_sources(plan, monkeypatch):
    store, day, _ = plan
    task = support.cards(store)["topics"]
    for key, hours in (("a", 24), ("b", 24), ("c", 48)):
        service.add_record(store, "metric", metric(key, 8, day=day, window_hours=hours))
    observed = []

    def respond(data):
        observed.append(data)
        if "tasks" in data:
            return "ops_metric_compare", {"id": "metric:import-a"}
        if "peers" in data:
            return "ops_source_read", {"id": "outside"}
        return {"plan": [{"id": task["id"], "instruction": "采用未知证据", "reason": "外部资料",
                          "evidence_ids": ["outside"], "requires_review": False}]}

    record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    operator_research.replan(store, store.policy()[1], day)
    assert [r["id"] for r in observed[1]["peers"]] == ["metric:import-b"]
    assert "error" in observed[2]
    assert support.cards(store)["topics"]["revision"] == task["revision"]


def test_retracted_source_during_tool_turn_cannot_drive_a_plan(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    task = support.cards(store)["topics"]

    def respond(data):
        if "tasks" in data:
            return "ops_source_search", {"query": "豆种"}
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='one'")
        return {"plan": [{"id": task["id"], "instruction": "使用撤回资料", "reason": "旧资料",
                          "evidence_ids": ["one"], "requires_review": False}]}

    record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="资料"):
        operator_research.replan(store, store.policy()[1], day)
    assert support.cards(store)["topics"]["revision"] == task["revision"]


def test_last_call_is_reserved_for_the_decision_even_without_sources(plan, monkeypatch):
    store, day, _ = plan
    store.run_options = {"model_calls": 1}
    choices = []
    requests = record_agent_requests(monkeypatch, lambda _: {"plan": []}, expected_tools=TOOLS,
                                     tool_choices=choices)
    operator_research.study(store, store.policy()[1], day)
    assert len(requests) == 1 and choices == ["none"]

"""A changed operating basis stops the running decision at the next read or send."""

from datetime import date, timedelta
import json
import pytest

from plugins.operations import operator_research, run_receipts
from plugins.operations.outcomes import StageSkipped
from tests.plugins import test_operations_plan_undo as support
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_decision_agent import TOOLS
from tests.plugins.test_operations_decision_guidance import (
    check_preserved,
    decision,
    expire,
    preference,
    set_goal,
)
from tests.plugins.test_operations_metric_recovery import sample_trial
from tests.plugins.test_operations_plan_limits import source

plan = support.plan


@pytest.mark.parametrize("change", ["goal", "memory", "trial", "source"])
def test_changed_inputs_stop_tool_dispatch_and_further_model_sends(plan, monkeypatch, change):
    store, day, _ = plan
    source(store, day)
    task = support.cards(store)["topics"]
    if change == "trial":
        row = sample_trial(store, (date.fromisoformat(day) - timedelta(days=1)).isoformat())
    else:
        row = preference(store, day)

    def respond(data):
        if "tasks" not in data:
            return decision(task)
        if change == "goal":
            set_goal(store, "新目标")
        elif change == "source":
            with store.connection() as db:
                db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='one'")
        else:
            expire(store, row, "remove")
        return "ops_source_read", {"id": "one", "query": "豆种"}

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    run = store.start_run(day, "study", "operator:study", store.policy()[0])
    with pytest.raises(StageSkipped) as stopped:
        operator_research.study(store, store.policy()[1], day)
    store.finish_run(run, "skipped", str(stopped.value))
    assert len(requests) == 1
    check_preserved(store, task)
    recorded = run_receipts.read(store, run)["run"]
    (turn,) = recorded["turns"]
    assert turn["outcome"] == "evidence_changed"
    assert turn["usage"]["requests"] == 1 and turn["usage"]["followups"] == 0
    assert turn["usage"]["tokens"] == 30
    assert not any(t["calls"] > t["issues"] for t in turn["tools"])
    assert "豆种" not in json.dumps(recorded, ensure_ascii=False)


def test_retraction_during_a_later_tool_does_not_charge_a_third_request(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    task = support.cards(store)["topics"]
    memory = preference(store, day)
    from plugins.operations import agent_tools

    description, properties, read = agent_tools.TOOLS["ops_source_read"]

    def finish(access, args):
        result = read(access, args)
        assert result["text"] == "读者询问豆种"
        expire(store, memory)
        return result

    def respond(data):
        if "tasks" in data:
            return "ops_source_search", {"query": "豆种"}
        if "error" in data or "text" in data:
            return decision(task)
        return "ops_source_read", {"id": "one", "query": "豆种"}

    monkeypatch.setitem(agent_tools.TOOLS, "ops_source_read", (description, properties, finish))
    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    run = store.start_run(day, "replan", "operator:replan", store.policy()[0])
    with pytest.raises(StageSkipped, match="经验"):
        operator_research.replan(store, store.policy()[1], day)
    store.finish_run(run, "skipped", "经验已变化")
    assert len(requests) == 2 and requests[1][: len(requests[0])] == requests[0]
    check_preserved(store, task)
    (turn,) = run_receipts.read(store, run)["run"]["turns"]
    assert turn["outcome"] == "evidence_changed"
    assert turn["usage"]["requests"] == 2 and turn["usage"]["followups"] == 1
    assert turn["usage"]["tokens"] == 60
    counts = {r["name"]: r for r in turn["tools"]}
    assert counts["ops_source_read"]["issues"] == 1
    assert counts["ops_source_search"]["issues"] == 0


def test_goal_updated_as_the_final_response_arrives_is_recorded_as_unused(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    task = support.cards(store)["topics"]

    def respond(data):
        set_goal(store, "改为介绍烘焙方法")
        return decision(task)

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    run = store.start_run(day, "study", "operator:final", store.policy()[0])
    with pytest.raises(StageSkipped, match="经营目标"):
        operator_research.study(store, store.policy()[1], day)
    store.finish_run(run, "skipped", "经营目标改变")
    assert len(requests) == 1
    (turn,) = run_receipts.read(store, run)["run"]["turns"]
    assert turn["outcome"] == "evidence_changed"
    assert turn["usage"]["requests"] == 1 and turn["usage"]["tokens"] == 30
    assert all(not r["calls"] for r in turn["tools"])
    check_preserved(store, task)


def test_triggering_a_normal_decision_keeps_its_prefix_and_actual_followups(plan, monkeypatch):
    store, day, _ = plan
    task = support.cards(store)["topics"]
    source(store, day)
    preference(store, day)

    def respond(data):
        if "tasks" in data:
            return "ops_source_read", {"id": "one", "query": "豆种"}
        assert data["text"] == "读者询问豆种"
        return decision(task)

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    run = store.start_run(day, "replan", "operator:keep", store.policy()[0])
    operator_research.replan(store, store.policy()[1], day)
    store.finish_run(run, "completed")
    assert len(requests) == 2 and requests[1][: len(requests[0])] == requests[0]
    (turn,) = run_receipts.read(store, run)["run"]["turns"]
    assert turn["outcome"] == "structured"
    assert turn["usage"]["requests"] == 2 and turn["usage"]["tokens"] == 60
    assert support.cards(store)["topics"]["instruction"] == "旧版到店建议"

"""Daily planning can recover from a lost connection without replaying other work."""
from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace

import httpx
from openai import RateLimitError
import pytest

from plugins.operations import model_budget_settings, operator_plan, runtime, workspace_runtime
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces


def setup_topic(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces()
    store = directory.store()
    now = datetime(2026, 12, 16, 3, tzinfo=UTC)
    version, policy = store.policy()
    policy.update(enabled=True, topic="咖啡店", goal="研究顾客需求", work_start="08:00", work_end="18:00")
    policy["modules"] = {k: k == "industry" for k in policy["modules"]}
    store.configure(policy, version)
    day = local_day(policy, now)
    store.put("source", {"day": day, "scope_topic": "咖啡店", "state": "read",
                         "text": "新手怎么选豆", "title": "顾客提问",
                         "url": "https://example.org/"}, "source")
    return store, now


def attempts(store):
    with store.connection() as db:
        return [tuple(row) for row in db.execute(
            "SELECT state,detail FROM runs WHERE stage='study' ORDER BY rowid"
        )]


def provider(**kwargs):
    return SimpleNamespace(usage={"total_tokens": 12}, choices=[
        SimpleNamespace(message=SimpleNamespace(content='{"plan":[]}'))
    ])


def transport(monkeypatch, send):
    """Simulate the Agent converting exhausted provider retries to a failed turn."""
    def create(*_):
        def run(message, **kwargs):
            try:
                result = agent._interruptible_api_call({"messages": [{"content": message}]})
            except (httpx.TransportError, RateLimitError):
                return {"failed": True, "error": "provider failed"}
            return {"final_response": result.choices[0].message.content, "api_calls": 1}

        agent = SimpleNamespace(
            run_conversation=run, close=lambda: None, session_total_tokens=12,
            _api_call_count=1, _interruptible_api_call=lambda request: send(**request),
        )
        return agent

    monkeypatch.setattr("plugins.operations.writing_agent._create", create)


def test_sleep_during_study_recovers_once_after_stable_wake(tmp_path, monkeypatch):
    store, now = setup_topic(tmp_path, monkeypatch)
    clock = SimpleNamespace(wall=1000, awake=100)
    monkeypatch.setattr("plugins.operations.store.now_iso", lambda: (now + timedelta(seconds=clock.wall - 1000)).isoformat())
    monkeypatch.setattr("plugins.operations.scheduling.clock_sample", lambda: (clock.wall, clock.awake))
    calls = []

    def send(**kwargs):
        calls.append(True)
        if len(calls) == 1:
            clock.wall += 914
            raise httpx.ConnectError("DNS lookup failed")
        return provider(**kwargs)

    transport(monkeypatch, send)
    workspace_runtime.dispatch(now)
    assert len(calls) == 1 and "睡眠" in attempts(store)[0][1]
    workspace_runtime.dispatch(now + timedelta(minutes=16))
    assert len(attempts(store)) == 1
    clock.wall += 60
    clock.awake += 60
    workspace_runtime.dispatch(now + timedelta(minutes=17))
    workspace_runtime.dispatch(now + timedelta(minutes=18))
    assert [s for s, _ in attempts(store)] == ["failed", "completed"]
    assert len(calls) == 2


def test_maintenance_wake_does_not_claim_or_charge_work(tmp_path, monkeypatch):
    store, now = setup_topic(tmp_path, monkeypatch)
    sample = (1000, 100)
    monkeypatch.setattr("plugins.operations.scheduling.clock_sample", lambda: sample)
    transport(monkeypatch, provider)
    workspace_runtime.dispatch(now.replace(hour=23) - timedelta(days=1))
    for minutes, sample in [(0, (1900, 102)), (15, (2800, 104)), (15, (2801, 105))]:
        result = json.loads(workspace_runtime.dispatch(now + timedelta(minutes=minutes)))
        assert result[0]["state"] == "pending"
    assert not attempts(store)
    assert model_budget_settings.read(store)["usage"]["calls"] == 0
    sample = (2861, 165)
    workspace_runtime.dispatch(now + timedelta(minutes=16))
    assert [s for s, _ in attempts(store)] == ["completed"]


@pytest.mark.parametrize(("error", "message", "count"), [
    (httpx.ConnectError("offline"), "连接失败", 3),
    (httpx.ReadTimeout("slow"), "超时", 3),
    (RateLimitError("limited", response=httpx.Response(
        429, request=httpx.Request("POST", "https://example.org/chat")
    ), body={}), "429", 1),
    (ValueError("错误的模型输出"), "错误的模型输出", 1),
])
def test_only_transient_planning_failures_retry_with_backoff(tmp_path, monkeypatch, error, message, count):
    store, now = setup_topic(tmp_path, monkeypatch)
    monkeypatch.setattr("plugins.operations.store.now_iso", lambda: instant.isoformat())

    def fail(**kwargs):
        raise error

    transport(monkeypatch, fail)
    instant = now
    runtime.tick(store, now, scheduled=True)
    assert message in attempts(store)[0][1]
    runtime.tick(store, now + timedelta(minutes=1), scheduled=True)
    assert len(attempts(store)) == 1
    for minutes in (3, 12, 15, 35):
        instant = now + timedelta(minutes=minutes)
        runtime.tick(Workspaces().store(), instant, scheduled=True)
        if minutes == 12:
            assert len(attempts(store)) == min(count, 2)
    assert len(attempts(store)) == count


@pytest.mark.parametrize("change", ["policy", "budget", "close", "recover"])
def test_recovery_respects_limits_and_original_instructions(tmp_path, monkeypatch, change):
    store, now = setup_topic(tmp_path, monkeypatch)
    monkeypatch.setattr("plugins.operations.store.now_iso", lambda: now.isoformat())
    seen = []

    def send(**kwargs):
        seen.append(json.loads(kwargs["messages"][-1]["content"])["operator_direction"])
        if len(seen) == 1:
            raise httpx.ConnectError("offline")
        return provider(**kwargs)

    transport(monkeypatch, send)
    version, policy = store.policy()
    day = local_day(policy, now)
    list(operator_plan.steps(store, policy, now, []))
    business = store.scope["business_id"]
    card = operator_plan.snapshot(store.workspace, business, day)
    task = next(t for t in card["tasks"] if t["stage"] == "study")
    operator_plan.revise(store, task["id"], {
        "action": "edit", "revision": task["revision"], "instruction": "重点看初次买豆的问题"
    }, now=now)
    runtime.tick(store, now, scheduled=True)
    assert seen == ["重点看初次买豆的问题"]
    later = now + timedelta(minutes=5)
    if change == "policy":
        store.configure({**policy, "work_end": "19:30"}, version)
    elif change == "budget":
        current = model_budget_settings.read(store)
        model_budget_settings.save(store, {"version": current["version"], "config": {**current["config"], "tokens": 0}})
    elif change == "close":
        later = now.replace(hour=11)
    workspace_runtime.dispatch(later)
    assert seen == ["重点看初次买豆的问题"] * (2 if change == "recover" else 1)
    assert len(attempts(store)) == len(seen)


def test_replan_retries_only_when_adjustable_work_remains(tmp_path, monkeypatch):
    store, now = setup_topic(tmp_path, monkeypatch)
    instant = now
    monkeypatch.setattr("plugins.operations.store.now_iso", lambda: instant.isoformat())
    transport(monkeypatch, provider)
    runtime.tick(store, now, scheduled=True)
    instant += timedelta(minutes=1)
    policy = store.policy()[1]
    day = local_day(policy, now)
    store.put("source", {"day": day, "scope_topic": "咖啡店", "state": "read",
                         "text": "想喝拿铁", "title": "新问题",
                         "url": "https://example.org/new"}, "other")

    def fail(**kwargs):
        raise httpx.ReadTimeout("lost")

    transport(monkeypatch, fail)
    runtime.tick(store, instant, scheduled=True)
    instant += timedelta(minutes=3)
    assert not list(operator_plan.steps(store, policy, instant, []))
    transport(monkeypatch, provider)
    runtime.tick(Workspaces().store(), instant, scheduled=True)
    with store.connection() as db:
        assert [tuple(row) for row in db.execute(
            "SELECT stage,state FROM runs ORDER BY rowid"
        )] == [("study", "completed"), ("replan", "failed"), ("replan", "completed")]

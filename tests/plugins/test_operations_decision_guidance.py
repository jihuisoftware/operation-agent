"""In-flight decisions lose authority when the user changes their business evidence."""

from datetime import date, timedelta

import pytest

from plugins.operations import model, operating_goals, operator_memory, operator_research, service
from plugins.operations.outcomes import StageSkipped
from tests.plugins import test_operations_plan_undo as support
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_decision_agent import TOOLS
from tests.plugins.test_operations_metric_recovery import sample_trial
from tests.plugins.test_operations_metric_windows import metric
from tests.plugins.test_operations_plan_limits import source

plan = support.plan


def set_goal(store, text):
    with store.connection() as db:
        revision = operating_goals.read(db, store.scope["business_id"])["revision"]
    return operating_goals.revise(store, dict(epoch=store.scope["run_epoch"], revision=revision, week=text))


def decision(task, ref="one"):
    return {
        "plan": [
            {
                "id": task["id"],
                "instruction": "旧版到店建议",
                "reason": "原有假设",
                "evidence_ids": [ref],
                "requires_review": False,
            }
        ],
        "gaps": [{"source_id": "one", "category": "受众需求", "question": "旧版关注点"}],
        "weekly": {
            "judgment": "旧周判断",
            "next_action": "继续原试验",
            "reconsider_if": "指标变化",
            "metric_ids": ["metric:import-sale"],
        },
        "experiences": [{"category": "受众反馈", "statement": "旧观察", "source_id": "one"}],
    }


def check_preserved(store, task):
    current = support.cards(store)["topics"]
    assert (current["instruction"], current["revision"], current["status"]) == (
        task["instruction"],
        task["revision"],
        task["status"],
    )
    with store.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM directory.resources WHERE kind='gap' OR json_extract(data,'$.judgment')='旧周判断' OR json_extract(data,'$.statement')='旧观察'"
        ).fetchone()
        assert not db.execute(
            "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
        ).fetchone()


def expire(store, row, action="expire"):
    return operator_memory.decide(
        store,
        "experience",
        row["id"],
        dict(action=action, epoch=store.scope["run_epoch"], revision=row["revision"]),
    )


@pytest.mark.parametrize("run", [operator_research.study, operator_research.replan])
@pytest.mark.parametrize("change", ["first", "replace", "restore"])
def test_goal_changes_during_decision_discard_plan_gaps_and_review(plan, monkeypatch, run, change):
    store, day, _ = plan
    source(store, day)
    service.add_record(store, "metric", metric("sale", 7, day=day))
    if change != "first":
        set_goal(store, "到店咨询")
    task = support.cards(store)["topics"]

    def respond(*args, completion):
        assert args[-1]["objectives"].get("week") == (None if change == "first" else "到店咨询")
        set_goal(store, "熟客复访")
        if change == "restore":
            set_goal(store, "到店咨询")
        return decision(task)

    monkeypatch.setattr(model, "generate", respond)
    with pytest.raises(StageSkipped, match="经营目标"):
        run(store, store.policy()[1], day)
    check_preserved(store, task)
    assert operating_goals.context(store, day)["week"] == ("到店咨询" if change == "restore" else "熟客复访")


@pytest.mark.parametrize("action", ["expire", "remove", "restore"])
def test_only_verified_trials_can_guide_a_committed_plan(plan, monkeypatch, action):
    store, day, _ = plan
    source(store, day)
    trial = sample_trial(store, (date.fromisoformat(day) - timedelta(days=1)).isoformat())
    task = support.cards(store)["topics"]

    def respond(*args, completion):
        assert [item["id"] for item in args[-1]["prior_trials"]] == [trial["id"]]
        if action == "restore":
            stopped = expire(store, trial)
            expire(store, stopped, "adopt")
        else:
            expire(store, trial, action)
        return decision(task, trial["id"])

    monkeypatch.setattr(model, "generate", respond)
    with pytest.raises(StageSkipped, match="经验|试验"):
        operator_research.study(store, store.policy()[1], day)
    check_preserved(store, task)


def preference(store, day, *, due=False):
    row = operator_memory.observation(store, "长期偏好", "优先解答到店路线", [], "", (), "route")
    if due:
        row["review_on"] = day
    else:
        row["status"] = "adopted"
    with store.connection() as db:
        operator_memory.save(db, store.scope["business_id"], "experience", row)
    return row


@pytest.mark.parametrize("due", [True, False])
def test_recalled_or_due_experience_retracted_while_generating_cannot_change_a_task(plan, monkeypatch, due):
    store, day, _ = plan
    source(store, day)
    row = preference(store, day, due=due)
    task = support.cards(store)["topics"]

    def respond(data):
        field = "review_due" if due else "business_experience"
        assert [r["id"] for r in data[field]] == ["route"]
        expire(store, row, "remove")
        return decision(task)

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    with pytest.raises(StageSkipped, match="经验|复盘"):
        operator_research.study(store, store.policy()[1], day)
    assert len(requests) == 1
    check_preserved(store, task)


def test_unrelated_unseen_memory_can_change_without_starving_a_decision(plan, monkeypatch):
    store, day, _ = plan
    task = support.cards(store)["topics"]
    source(store, day)

    def respond(data):
        assert not data["business_experience"] and not data["prior_trials"]
        operator_memory.remember(store, "视觉风格", "采用暖色", [], platform="another-site")
        return decision(task)

    requests = record_agent_requests(monkeypatch, respond, expected_tools=TOOLS)
    operator_research.replan(store, store.policy()[1], day)
    assert len(requests) == 1
    assert support.cards(store)["topics"]["instruction"] == "旧版到店建议"


def test_an_independent_weekly_decision_cannot_mix_with_a_plan_already_in_flight(plan, monkeypatch):
    from plugins.operations import operator_experiments

    store, day, _ = plan
    source(store, day)
    ref = service.add_record(store, "metric", metric("sale", 7, day=day))
    task = support.cards(store)["topics"]

    def respond(*args, completion):
        assert "weekly_direction" not in args[-1]
        with store.connection() as db:
            operator_experiments.weekly(
                store,
                db,
                day,
                store.objects("metric"),
                dict(judgment="另一次复盘", next_action="先核对", reconsider_if="复访变化", metric_ids=[ref]),
            )
        return decision(task)

    monkeypatch.setattr(model, "generate", respond)
    with pytest.raises(StageSkipped, match="本周经营判断"):
        operator_research.replan(store, store.policy()[1], day)
    assert "另一次复盘" in str(operator_experiments.report_lines(store, day))
    check_preserved(store, task)


def test_retracted_input_between_selection_and_send_uses_no_model_request(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    row = preference(store, day)
    task = support.cards(store)["topics"]
    enrich = operator_research.memory_input

    def retire(*args):
        data = enrich(*args)
        assert data["business_experience"][0]["id"] == row["id"]
        expire(store, row)
        return data

    monkeypatch.setattr(operator_research, "memory_input", retire)
    monkeypatch.setattr(model, "generate", lambda *a, **kw: pytest.fail("已撤回的依据不能发送"))
    with pytest.raises(StageSkipped, match="经验"):
        operator_research.study(store, store.policy()[1], day)
    check_preserved(store, task)

"""Daily decisions and their retrospective must use the same evidence at commit time."""

import pytest

from plugins.operations import model, operator_memory, operator_planning, operator_research, service
from plugins.operations.outcomes import StageSkipped
from tests.plugins.test_operations_metric_windows import metric
from tests.plugins.test_operations_plan_limits import source
from tests.plugins import test_operations_plan_undo as support

cards = support.cards
plan = support.plan


def reading(day, **changes):
    row = metric("article", 6, day=day, surface="web", observed_at=day + "T03:00:00Z",
                 publication_id="post", id="browser")
    return {**row, **changes}


def proposal(task):
    return {
        "plan": [{"id": task["id"], "instruction": "写门店时间", "reason": "近期咨询变化",
                  "evidence_ids": ["metric:browser"], "requires_review": False}],
        "gaps": [{"source_id": "one", "category": "受众需求", "question": "复访需求？"}],
        "weekly": {"judgment": "咨询增加", "next_action": "观察复访", "reconsider_if": "咨询下降",
                   "metric_ids": ["metric:browser"]},
    }


def saved(store, kind):
    with store.workspace.connection() as db:
        return operator_memory.records(db, store.scope["business_id"], kind)


@pytest.mark.parametrize("initial", [True, False])
def test_phone_conflict_during_generation_rejects_the_entire_old_decision(plan, monkeypatch, initial):
    store, day, _ = plan
    source(store, day)
    service.add_record(store, "metric", reading(day))
    original = cards(store)["topics"]

    def generate(_store, _policy, _day, _instruction, data, *, completion):
        assert [r["value"] for r in data["metrics"]] == [6]
        service.add_record(store, "metric", reading(day, surface="app", value=0, id="phone",
                                                     observed_at=day + "T11:00:00+08:00"))
        return proposal(original)

    monkeypatch.setattr(model, "generate", generate)
    run = operator_research.study if initial else operator_research.replan
    with pytest.raises(StageSkipped, match="指标"):
        run(store, store.policy()[1], day)
    assert cards(store)["topics"]["revision"] == original["revision"]
    assert not saved(store, "weekly") and not saved(store, "gap")
    assert len(store.objects("metric")) == 2


def test_weekly_save_failure_rolls_back_tasks_and_gaps(plan, monkeypatch):
    store, day, _ = plan
    source(store, day)
    service.add_record(store, "metric", reading(day))
    original = cards(store)["topics"]
    monkeypatch.setattr(model, "generate", lambda *_, completion: proposal(original))
    save = operator_memory.save

    def fail_week(db, business, kind, row):
        if kind == "weekly":
            raise RuntimeError("周报写入失败")
        save(db, business, kind, row)

    with monkeypatch.context() as patch:
        patch.setattr(operator_memory, "save", fail_week)
        with pytest.raises(RuntimeError, match="周报写入失败"):
            operator_research.study(store, store.policy()[1], day)
    assert cards(store)["topics"]["revision"] == original["revision"]
    assert not saved(store, "weekly") and not saved(store, "gap")
    operator_research.study(store, store.policy()[1], day)
    assert cards(store)["topics"]["instruction"] == "写门店时间"
    assert len(saved(store, "gap")) == len(saved(store, "weekly")) == 1


def test_debug_future_and_duplicate_imports_do_not_evict_or_invalidate_evidence(plan, monkeypatch):
    store, day, _ = plan
    service.add_record(store, "metric", reading(day))
    task = cards(store)["topics"]

    def generate(_store, _policy, _day, _instruction, data, *, completion):
        assert [r["id"] for r in data["metrics"]] == ["metric:browser"]
        for i in range(101):
            store.put("metric", reading(day, debug_id=str(i)))
        service.add_record(store, "metric", reading(day, value=999))
        service.add_record(store, "metric", reading("2099-12-01", id="future"))
        return proposal(task)

    monkeypatch.setattr(model, "generate", generate)
    operator_research.study(store, store.policy()[1], day)
    assert [r["id"] for r in operator_planning.inputs(store, day)[2]] == ["metric:browser"]
    assert cards(store)["topics"]["instruction"] == "写门店时间"


@pytest.mark.parametrize(("changes", "stale"), [
    ({"value": 0}, True),
    ({"value": None, "observed_at": "04:00:00Z"}, True),
    ({"value": 6, "observed_at": "04:00:00Z"}, True),
    ({"value": 1, "observed_at": "02:59:59Z"}, False),
    ({"value": 6}, False),
    ({"account_id": "another", "value": 9}, False),
    ({"window_hours": 12, "value": 9}, False),
    ({"publication_id": "another", "value": 9}, False),
    ({"debug_id": "debug", "value": 9}, False),
    ({"visibility": "private", "value": 9}, False),
])
def test_late_import_only_retires_weekly_advice_based_on_the_changed_reading(plan, monkeypatch, changes, stale):
    from plugins.operations import operator_experiments, operator_plan

    store, day, _ = plan
    service.add_record(store, "metric", reading(day))
    task = cards(store)["topics"]
    monkeypatch.setattr(model, "generate", lambda *_, completion: {"weekly": proposal(task)["weekly"]})
    operator_research.study(store, store.policy()[1], day)
    original, = saved(store, "weekly")
    args = {"observed_at": "11:00:00+08:00", **changes}
    args["observed_at"] = day + "T" + args["observed_at"]
    service.add_record(store, "metric", reading(day, id="phone", content_id="phone-copy", surface="app", **args))
    week, = operator_plan.snapshot(store.workspace, store.scope["business_id"], day)["weekly"]
    assert week["evidence"] == original["evidence"] and week["judgment"] == original["judgment"]
    assert bool(week.get("superseded")) == stale
    assert ("咨询增加" in str(operator_experiments.report_lines(store, day))) != stale
    prompts = []

    def decide(_store, _policy, _day, _instruction, data, *, completion):
        prompts.append(data)
        return {}

    monkeypatch.setattr(model, "generate", decide)
    operator_research.replan(store, store.policy()[1], day)
    assert ("weekly_direction" in prompts[0]) != stale
    assert cards(store)["topics"]["revision"] == task["revision"]


def test_weekly_rechecks_citations_beyond_the_six_values_shown_on_screen(plan, monkeypatch):
    store, day, _ = plan
    for index in range(7):
        service.add_record(store, "metric", reading(day, id=str(index), content_id=str(index), publication_id=str(index)))
    week = proposal(cards(store)["topics"])["weekly"]
    week["metric_ids"] = [f"metric:{i}" for i in range(7)]
    monkeypatch.setattr(model, "generate", lambda *_, completion: {"weekly": week})
    operator_research.study(store, store.policy()[1], day)
    row, = saved(store, "weekly")
    assert [r["id"] for r in row["evidence"]] == week["metric_ids"][:6]
    service.add_record(store, "metric", reading(day, value=0, id="changed", surface="app", publication_id="6"))
    assert saved(store, "weekly")[0].get("superseded")

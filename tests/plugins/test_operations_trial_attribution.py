"""Contradictions at a reported publication must not teach the next operating plan."""
from datetime import UTC, datetime, timedelta, timezone

import pytest

from plugins.operations import analysis_data, business_strategy, feedback, operator_experiments, operator_memory
from plugins.operations import operator_planning, platform_trials, service
from plugins.operations.outcomes import StageSkipped
from plugins.operations.planning import limits
from plugins.operations.planning.readings import Decision, readings
from tests.plugins import test_operations_trial_byline as byline
from tests.plugins import test_operations_trial_web_check as web

lesson = web.lesson


def sample(day, **changes):
    return dict({"day": day, "name": "咨询", "unit": "次", "value": 8,
                 "window_hours": 24, "definition": "新增咨询"}, **changes)


def measure(store, ctx, key, day, **changes):
    row, = platform_trials.drafts(store)
    result = platform_trials.record(store, key, dict(epoch=ctx["epoch"], action="measure", revision=row["revision"],
                                                     **sample(day, **changes)))
    return result["measurements"][-1]["id"]


def imported(store, day, name, **changes):
    service.add_record(store, "metric", sample(day, id=name, content_id=name, account_id="shop",
                                             platform="public.example.org", source="手动导入", **changes))


def compare(call, link, changed):
    page = web.preview(call, link, title="已被替换" if changed else web.articles.TITLE)
    return call("article_compare", **link, path=web.PATH, preview=page["preview"])["web_check"]


def week(store):
    with store.workspace.connection() as db:
        row, = operator_memory.records(db, store.scope["business_id"], "weekly")
        return row


def test_web_difference_removes_plan_inputs_and_retires_advice_but_preserves_measurements(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    day = receipt["day"]
    ref = measure(store, ctx, key, day)
    imported(store, day, "other", value=2)
    decisions = operator_planning.inputs(store, day)[2]
    assert {row["id"] for row in decisions} == {ref, "metric:other"}
    assert len(feedback.review(store, day)["suggestions"]) == 1
    directory = store.workspace
    catalog = directory.catalog()
    business_strategy.coordinate(directory, catalog, catalog["topics"], datetime.now(UTC))
    assert business_strategy.context(store, day)["topics"][0]["signals"]
    with store.connection() as db:
        operator_experiments.weekly(store, db, day, decisions, {
            "judgment": "样稿带来咨询", "next_action": "再次试稿", "reconsider_if": "出现差异", "metric_ids": [ref],
        })
    before, = platform_trials.drafts(store)
    expected = limits.capture(store, store.policy()[1])
    assert not week(store).get("superseded")
    compare(call, link, True)
    assert not business_strategy.context(store, day)
    blocked = limits.capture(store, store.policy()[1])
    assert blocked.disputed == 1 and "暂停用于经营分析" in str(blocked.summary())
    assert key not in str(blocked.summary()) and receipt["url"] not in str(blocked.summary())
    assert [m["id"] for m in analysis_data.operational_metrics(store, {"start": day, "end": day})] == ["metric:other"]
    with store.connection() as db:
        with pytest.raises(StageSkipped, match="指标"):
            Decision(decisions, None, {}).check(db, day)
        assert [row["id"] for row in readings(db, day)] == ["metric:other"]
        signal, = business_strategy.changes(db, day)
        assert signal["value"] == 2 and signal["samples"][1] == 1
    assert not feedback.review(store, day)["suggestions"]
    assert week(store)["superseded"]
    row, = platform_trials.drafts(store)
    assert row["measurements"] == before["measurements"] and row["web_check"]["disputes"] == ["text"]
    assert row["publication_url"] == receipt["url"]
    assert len(store.objects("metric")) == 2
    assert not store.objects("content_release")
    compare(call, link, False)
    assert len(operator_planning.inputs(store, day)[2]) == 2
    assert week(store)["superseded"], "prior advice must not revive automatically"
    assert limits.capture(store, store.policy()[1]).disputed == 0
    with pytest.raises(StageSkipped):
        operator_planning.apply(store, day, [], [], {}, expected=expected)


def test_a_conflict_from_an_earlier_build_is_adopted_once_on_reopen(lesson):
    _, store, _, ctx, key, receipt = web.setup(lesson)
    day = receipt["day"]
    ref = measure(store, ctx, key, day)
    with store.connection() as db:
        operator_experiments.weekly(store, db, day, readings(db, day), {
            "judgment": "考虑推广", "next_action": "选择渠道", "reconsider_if": "出现差异", "metric_ids": [ref],
        })
        db.execute("""UPDATE objects SET data=json_set(data,'$.web_check',json_object('state','different'))
                      WHERE kind='platform_receipt'""")
    assert not week(store).get("superseded")
    reopened = store.workspace.store()
    assert week(reopened)["superseded"]
    prior = reopened.objects("platform_receipt")
    assert prior[0]["web_check"]["disputes"] == ["text"]
    assert reopened.workspace.store().objects("platform_receipt") == prior
    assert len(reopened.objects("metric")) == 1
    assert not operator_planning.inputs(reopened, day)[2]


def test_partial_checks_do_not_clear_other_disputes_or_allow_new_readings_through_aliases(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    day = receipt["day"]
    midnight = datetime.fromisoformat(day).replace(tzinfo=timezone(timedelta(hours=8)))
    stamp = midnight.astimezone(UTC)

    def verify(account, at):
        permit = byline.start(call, link)
        return call("article_byline_finish", **link, **byline.reply(permit, account, at))["web_check"]

    verify("wrong", (stamp - timedelta(seconds=1)).isoformat())
    compare(call, link, False)
    measure(store, ctx, key, day)
    imported(store, day, "phone-copy", publication_id=receipt["url"] + "?utm_source=mobile")
    imported(store, day, "unrelated", publication_id="separate")
    assert [r["id"] for r in operator_planning.inputs(store, day)[2]] == ["metric:unrelated"]
    assert verify("", "")["disputes"] == ["author", "day"]
    assert verify("shop", "")["disputes"] == ["day"]
    assert len(store.objects("metric")) == 3
    assert not verify("shop", stamp.isoformat()).get("disputes")
    assert len(operator_planning.inputs(store, day)[2]) == 3
    assert not store.objects("content_release")


def test_dispute_retires_only_the_cited_experiment_and_platform_review(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    day = receipt["day"]
    ref = measure(store, ctx, key, day)
    business = store.scope["business_id"]
    with store.connection() as db:
        candidate, = operator_memory.records(db, business, "candidate")
        candidate.update(conclusion="旧结论", metric_ids=[ref], last_review=day)
        operator_memory.save(db, business, "candidate", candidate)
        for name, metric in (("cited", ref), ("other", "other")):
            operator_memory.save(db, business, "experience", dict(
                id=name, topic_id=store.scope["id"], status="observing", category="内容实验",
                statement="保留历史", evidence=[], revision=1, guidance="prefer", last_review=day,
                observations=[{"metric_ids": [metric], "day": day}]))
    compare(call, link, True)
    with store.workspace.connection() as db:
        items = {row["id"]: row for row in operator_memory.records(db, business, "experience")}
        updated, = operator_memory.records(db, business, "candidate")
    assert items["cited"]["observations"][0]["superseded"] and items["cited"]["guidance"] == "observe"
    assert items["other"]["guidance"] == "prefer"
    assert updated["conclusion"] != "旧结论" and updated["status"] == "trial"
    assert platform_trials.subjects(store, updated) == []

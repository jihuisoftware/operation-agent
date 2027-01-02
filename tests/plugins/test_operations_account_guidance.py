"""Metric-derived advice follows the observed author, never just the platform name."""
from datetime import UTC, datetime

import pytest

from plugins.operations import model, operator_memory, operator_plan, operator_research, writing_preferences
from plugins.operations.policy import local_day
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_advice_evidence as advice
from tests.plugins import test_operations_platform_review_updates as reviews
from tests.plugins import test_operations_trial_generation as generate
from tests.plugins import test_operations_trial_assignment as assignments

desk = generate.desk
plan = assignments.plan


def adopted(store):
    row, = reviews.records(store, "experience")
    return row


@pytest.mark.parametrize("state,account", [("logged_in", "other"), ("unknown", "author"),
                                           ("verification", "author"), ("logged_out", "author")])
def test_mismatched_or_unconfirmed_login_excludes_only_account_findings(desk, monkeypatch, state, account):
    reviews.seed(desk)
    original = adopted(desk)
    advice.author(desk)
    pending, calls = advice.proposal(desk, monkeypatch)
    assert reviews.STATEMENT in calls[0]["已采用经验"]
    generate.login(desk, advice.SITE, state, account)
    assert advice.proposal(desk, monkeypatch)[1][0]["已采用经验"] == [advice.STATEMENT]
    day = local_day(desk.policy()[1])
    indexed = operator_memory.retrieve(desk, day, "标题", platform=advice.SITE)
    assert [r["statement"] for r in indexed] == [advice.STATEMENT]
    with pytest.raises(DraftConflict, match="依据"):
        writing_preferences.update(desk, dict(pending, action="save"))
    assert original in reviews.records(desk, "experience")


def test_returning_to_an_account_requires_a_new_proposal_but_preserves_the_decision(desk, monkeypatch):
    reviews.seed(desk)
    pending, _ = advice.proposal(desk, monkeypatch)
    generate.login(desk, advice.SITE, account="other")
    generate.login(desk, advice.SITE)
    with pytest.raises(DraftConflict, match="依据"):
        writing_preferences.update(desk, dict(pending, action="save"))
    fresh, calls = advice.proposal(desk, monkeypatch)
    assert calls[0]["已采用经验"] == [reviews.STATEMENT]
    assert writing_preferences.update(desk, dict(fresh, action="save"))["values"] == fresh["values"]


def review_for_trial(store, monkeypatch, *, signed=True):
    policy, day, platform = generate.setup(store, monkeypatch, signed=signed)
    store.put("metric", dict(content_id="original", day=day, account_id="author", platform=platform["platform"],
                             name="咨询", unit="人", definition="按人去重", value=3, window_hours=24))
    metric, = store.objects("metric")
    reviews.review(store, metric, day)
    candidate, = reviews.records(store, "candidate")
    operator_memory.decide(store, "candidate", candidate["id"],
                           dict(epoch=store.scope["run_epoch"], action="renew", revision=candidate["revision"]))
    return policy, day


@pytest.mark.parametrize("decision", ["observe", "remove", "expire", "keep", "manual"])
def test_trial_drafts_use_the_review_once_and_respect_its_withdrawal(desk, monkeypatch, decision):
    policy, day = review_for_trial(desk, monkeypatch, signed=decision != "manual")
    if decision not in ("keep", "manual"):
        advice.decide(desk, adopted(desk), decision)
    seen = []

    def capture(_store, _policy, _day, _prompt, data):
        seen.append(data)
        return generate.DRAFT

    monkeypatch.setattr(model, "generate", capture)
    operator_research.trial(desk, policy, day)
    expected = int(decision == "keep")
    assert str(seen[0]).count(reviews.STATEMENT) == expected
    assert reviews.previous.card(desk)["basis"]["experience"] == {"total": expected, "changed": 0}
    if expected:
        advice.decide(desk, adopted(desk), "observe")
        assert reviews.previous.card(desk)["basis"]["experience"]["changed"] == 1


def test_snapshot_explains_account_scope_and_refuses_an_unconfirmed_trial(desk):
    reviews.seed(desk)
    row = adopted(desk)

    def snapshot():
        item, = operator_plan.snapshot(desk.workspace, desk.scope["business_id"])["experiences"]
        return item

    assert snapshot()["writing_account"] == "matched"
    generate.login(desk, advice.SITE, state="unknown")
    assert snapshot()["writing_account"] == "unconfirmed"
    with pytest.raises(ValueError, match="账号"):
        advice.decide(desk, row, "trial")
    assert adopted(desk) == row
    advice.decide(desk, row, "observe")
    assert adopted(desk)["status"] == "observing"


def test_only_confirmed_account_trials_reach_platform_writing_even_with_other_newer_trials(desk, monkeypatch):
    from plugins.operations.operator_evidence import grounded_input

    current = advice.trial(desk, "local")
    with desk.workspace.connection() as db:
        for number in range(7):
            rows = [dict(r, account_id="other") for r in current["observations"]]
            operator_memory.save(db, desk.scope["business_id"], "experience",
                                 dict(current, id="other-" + str(number), observations=rows))
    desk.plan_task_id = "writing"
    policy = desk.policy()[1]

    def prepare():
        return grounded_input(desk, policy, local_day(policy), {}, sources=[], platform=advice.SITE)

    assert [r["id"] for r in prepare()["prior_trials"]] == [current["id"]]
    pending, calls = advice.proposal(desk, monkeypatch)
    assert len(calls[0]["已验证试验"]) == 1
    generate.login(desk, advice.SITE, state="verification", account="local")
    assert not prepare().get("prior_trials")
    assert not advice.proposal(desk, monkeypatch)[1][0]["已验证试验"]
    with pytest.raises(DraftConflict, match="依据"):
        writing_preferences.update(desk, dict(pending, action="save"))


def test_newer_foreign_evidence_cannot_crowd_out_an_adopted_review(desk, monkeypatch):
    reviews.seed(desk)
    row = adopted(desk)
    with desk.workspace.connection() as db:
        for number in range(49):
            operator_memory.save(db, desk.scope["business_id"], "experience",
                                 dict(row, id=f"other-{number}", statement="标题写作口吻长期偏好",
                                      evidence=[dict(row["evidence"][0], account_id="other")]))
    assert advice.proposal(desk, monkeypatch)[1][0]["已采用经验"] == [reviews.STATEMENT]
    day = local_day(desk.policy()[1])
    assert [r["id"] for r in operator_memory.retrieve(desk, day, "标题写作", platform=advice.SITE)] == [row["id"]]


def test_withdrawing_a_review_during_writing_discards_only_the_inflight_draft(desk, monkeypatch):
    policy, day = review_for_trial(desk, monkeypatch)

    def withdraw(_store, _policy, _day, _prompt, data):
        assert data["business_experience"][0]["statement"] == reviews.STATEMENT
        advice.decide(desk, adopted(desk), "observe")
        return generate.DRAFT

    monkeypatch.setattr(model, "generate", withdraw)
    with pytest.raises(generate.StageSkipped, match="依据"):
        operator_research.trial(desk, policy, day)
    generate.assert_clean(desk)
    assert adopted(desk)["status"] == "observing"


def test_waiting_account_trial_does_not_change_a_task_when_the_author_switches(plan):
    from tests.plugins.test_operations_trial_routing import candidate

    store, day, slots = plan
    task = assignments.support.cards(store)["topics"]
    operator_plan.revise(store, task["id"], dict(revision=task["revision"], action="edit", instruction="核对门店地址"))
    generate.login(store, advice.SITE)
    item = operator_memory.observation(store, "平台特点", "先给出采访要点",
                                       [dict(content_id="post", account_id="author", platform=advice.SITE)],
                                       advice.SITE, [], "test-review")
    with store.workspace.connection() as db:
        operator_memory.save(db, store.scope["business_id"], "experience", item)
    assignments.change(store, item)
    assert assignments.experience(store)["trial_state"] == "waiting"
    generate.login(store, advice.SITE, account="other")
    policy = store.policy()[1]
    slots = slots + [candidate(store, day, "douyin", "人工发布")]
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots))
    cards = assignments.support.cards(store)
    assert assignments.experience(store)["trial_state"] == "waiting"
    assert item["statement"] not in cards["trial"]["reason"]
    assert cards["topics"]["instruction"] == "核对门店地址"
    matching = candidate(store, day)
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots + [matching]))
    assigned = assignments.experience(store)["trial_task_id"]
    assert assigned != cards["trial"]["id"]
    target, = [task for task in operator_plan.snapshot(store.workspace, store.scope["business_id"])["tasks"]
               if task["id"] == assigned]
    assert target["accounts"] == {advice.SITE: "author"}


def test_account_change_during_recommendation_cannot_return_a_stale_proposal(desk, monkeypatch):
    from plugins.operations import writing_learning
    from tests.plugins.test_operations_preference_adoption import request

    reviews.seed(desk)
    page = writing_preferences.catalog(desk, advice.SITE)

    def change_login(_store, _policy, _day, _prompt, data, **_):
        assert data["已采用经验"] == [reviews.STATEMENT]
        generate.login(desk, advice.SITE, account="other")
        return {"values": page["values"], "reason": "原账号的写法"}

    monkeypatch.setattr(writing_learning.model, "generate", change_login)
    with pytest.raises(DraftConflict, match="依据"):
        writing_learning.generate(desk, dict(request(page), mode="suggest"))
    assert writing_preferences.catalog(desk, advice.SITE)["values"] == page["values"]
    assert not advice.proposal(desk, monkeypatch)[1][0]["已采用经验"]

"""A one-day experiment belongs to an eligible task on its own platform and account."""
from datetime import UTC, date, datetime, timedelta

import pytest

from plugins.operations import model, operator_experiments, operator_memory, operator_plan, platform_discovery, runtime
from plugins.operations import platform_trials
from plugins.operations.policy import local_day
from tests.plugins import test_operations_trial_generation as generate

desk = generate.desk
SITE = "zhihu"


def candidate(store, day, site=SITE, account="author"):
    url = f"https://www.{site}.com/"
    platform_discovery.discover(store, day, [dict(source_id="demo-" + site, url=url, reason="公开观察")],
                                [dict(id="demo-" + site, url=url)])
    if account != "人工发布":
        generate.login(store, site, account=account)
    item = generate.start(store, day, site, account)
    return day, "trial", "operator:trial:" + item["id"]


def schedule(store, *slots):
    list(operator_plan.scheduled(store, store.policy()[1], datetime.now(UTC), list(slots)))


def board(store):
    return operator_plan.snapshot(store.workspace, store.scope["business_id"])


def find(store, key):
    return next(row for row in board(store)["experiences"] if row["id"] == key)


def change(store, row, action="trial"):
    return operator_memory.decide(store, "experience", row["id"], dict(
        action=action, revision=row["revision"], epoch=store.scope["run_epoch"]))


def request_trial(store, key="test", site=SITE, owner="author"):
    evidence = [dict(content_id="earlier", account_id=owner, platform=site)] if owner else []
    row = operator_memory.observation(store, "平台特点", "先说明目的再采访" + key, evidence, site, [], key)
    with store.workspace.connection() as db:
        operator_memory.save(db, store.scope["business_id"], "experience", row)
    return change(store, row)


def test_platform_trial_skips_other_slots_and_supports_withdrawal_before_execution(desk):
    day = local_day(desk.policy()[1])
    matching = candidate(desk, day)
    other = candidate(desk, day, "douyin", "人工发布")
    schedule(desk, (day, "topics", "daily:topics"), other)
    before = board(desk)["tasks"]
    waiting = request_trial(desk)
    assert not waiting.get("trial_task_id")
    assert board(desk)["tasks"] == before

    schedule(desk, matching)
    choice = find(desk, "test")
    target = next(t for t in board(desk)["tasks"] if t["id"] == choice["trial_task_id"])
    assert target["accounts"] == {SITE: "author"} and choice["trial_state"] == "assigned"
    assert choice["trial_target"] == "知乎 · 试运营样稿" and not choice["trial_mismatch"]
    assert target["reason"].endswith(choice["statement"])
    change(desk, choice, "cancel_trial")
    original = next(t for t in board(desk)["tasks"] if t["id"] == target["id"])
    assert original["reason"] == target["changes"][0]["previous_reason"]
    assert not find(desk, "test").get("trial_task_id")


def test_an_unmatched_waiter_cannot_starve_a_later_eligible_experiment(desk):
    day = local_day(desk.policy()[1])
    target = candidate(desk, day)
    request_trial(desk, "a", "douyin", "")
    request_trial(desk, "b")
    schedule(desk, target)
    assert find(desk, "a")["trial_state"] == "waiting"
    assert find(desk, "b")["trial_state"] == "assigned"
    task, = board(desk)["tasks"]
    assert task["reason"].endswith("先说明目的再采访b")
    schedule(desk, target)
    assert board(desk)["tasks"] == [task]


@pytest.mark.parametrize("expected", ["other", "人工发布"])
def test_a_matching_login_does_not_override_the_actual_trial_owner(desk, expected):
    day = local_day(desk.policy()[1])
    slot = candidate(desk, day, account=expected)
    generate.login(desk, SITE)
    schedule(desk, slot)
    task, = board(desk)["tasks"]
    request_trial(desk)
    assert find(desk, "test")["trial_state"] == "waiting"
    assert board(desk)["tasks"] == [task]


def produce(desk, monkeypatch, shared=False):
    policy, day, _ = generate.setup(desk, monkeypatch, signed=True)
    slot = (day, "trial", desk.daily_slot)
    if shared:
        item = operator_memory.author(desk, dict(epoch=desk.scope["run_epoch"], category="内容实验",
                                                 statement="开头只问一个问题"))
        change(desk, item)
        key = item["id"]
    else:
        request_trial(desk)
        key = "test"
    schedule(desk, slot)
    version = desk.policy()[0]
    run = desk.start_run(day, "trial", desk.daily_slot, version)
    assert run and desk.plan_task_id
    used = []

    def generate_trial(_store, _policy, _day, _prompt, inputs):
        used.extend(inputs["business_experience"])
        return generate.DRAFT

    monkeypatch.setattr(model, "generate", generate_trial)
    runtime._execute(desk, policy, day, version, "trial", run)
    assert [item["id"] for item in used] == [key]
    draft, = desk.objects("platform_draft")
    choice = find(desk, key)
    assert choice["trial_state"] == "locked"
    rows = [dict(id=f"{account}-{content}", account_id=account, platform=SITE, day=day,
                 name="有效咨询", unit="人", definition="按人去重", content_id=content, value=value, window_hours=24)
            for account in ("other", "author") for content, value in ((draft["id"], 5), ("baseline", 1))]
    return draft["id"], choice, rows


def report(store):
    draft, = platform_trials.drafts(store)
    return platform_trials.record(store, draft["id"], dict(
        action="report", revision=0, target_topic=store.scope["id"], epoch=store.scope["run_epoch"],
        published_day=draft["day"], report_version=draft["reporting"]["version"], report_id="a"*32,
        confirmed="yes", account_id="author", url="https://www.zhihu.com/question/123/answer/456"))


def decision(store, state):
    draft, = platform_trials.drafts(store)
    return dict(action="application", revision=draft["revision"], target_topic=store.scope["id"],
                epoch=store.scope["run_epoch"], version=draft["application"]["version"], choice=state)


@pytest.mark.parametrize("shared", [False, True])
def test_real_trial_writing_and_comparison_follow_the_same_account(desk, monkeypatch, shared):
    draft_id, choice, rows = produce(desk, monkeypatch, shared)
    day = choice["trial_day"]
    receipt = report(desk)
    for row in rows:
        if row["content_id"] == draft_id:
            row["publication_key"] = receipt["publication_key"]
    platform_trials.record(desk, draft_id, decision(desk, "applied"))
    comparisons, _ = operator_experiments.evidence_for_review(desk, choice, rows)
    assert [item["account_id"] for item in comparisons] == ["author"]
    assert comparisons[0]["observed"] == ["author-" + draft_id]
    later = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    for observed in (day, later):
        period = [dict(row, day=observed, id=row["id"] + observed) for row in rows]
        groups, _ = operator_experiments.evidence_for_review(desk, choice, period)
        assert [g["account_id"] for g in groups] == ["author"]
        prior = dict(choice, comparisons=groups)
        assert operator_experiments.record_outcome(choice, prior, {r["id"]: r for r in period}, observed)
    assert choice["guidance"] == "prefer" and len(choice["observations"]) == 2


def test_repeating_a_trial_keeps_the_author_even_after_the_observation_series_is_reset(desk):
    from tests.plugins.test_operations_advice_evidence import trial

    original = trial(desk, "local")
    choice = change(desk, original)
    assert not choice["observations"]
    day = local_day(desk.policy()[1])
    schedule(desk, candidate(desk, day, account="other"))
    latest = find(desk, choice["id"])
    assert latest["trial_state"] == "waiting" and latest["writing_account"] == "unconfirmed"
    change(desk, latest, "cancel_trial")
    assert not find(desk, choice["id"]).get("trial_task_id")


def test_shared_experiment_can_still_use_a_neutral_task_while_an_account_waits(desk):
    day = local_day(desk.policy()[1])
    target = candidate(desk, day)
    generic = operator_memory.author(desk, dict(epoch=desk.scope["run_epoch"], category="内容实验",
                                                statement="只试一次短句开头"))
    change(desk, generic)
    request_trial(desk)
    schedule(desk, (day, "topics", "daily:topics"), target)
    items = {t["stage"]: t for t in board(desk)["tasks"]}
    assert find(desk, generic["id"])["trial_task_id"] == items["topics"]["id"]
    assert find(desk, "test")["trial_task_id"] == items["trial"]["id"]
    assert items["topics"]["changes"][0]["actor"] == "operator"

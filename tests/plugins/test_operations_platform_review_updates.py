"""A platform review only informs future drafts while its cited readings stand."""
from datetime import timedelta
import sqlite3

import pytest

from plugins.operations import operator_memory, platform_trials, writing_preferences
from plugins.operations.metric_samples import instant
from plugins.operations.planning import reviews
from plugins.operations.policy import local_day
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_trial_corrections as previous

desk = previous.desk
STATEMENT = "标题先用问题引出复盘"


def records(store, kind):
    with store.workspace.connection() as db:
        return operator_memory.records(db, store.scope["business_id"], kind)


def assess(store, metric, day):
    platform, = records(store, "candidate")
    key = metric["content_id"]
    prior = dict(platform, trial_subjects=[key], trial_accounts={key: metric["account_id"]})
    result = dict(id=prior["id"], metric_ids=[metric["id"]], conclusion=STATEMENT)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        reviews.retrospective(store, db, day, [prior], [metric], [result])


def review(store, metric, day):
    assess(store, metric, day)
    finding, = [r for r in records(store, "experience") if r["evidence"][0]["id"] == metric["id"]]
    operator_memory.decide(store, "experience", finding["id"],
                           dict(epoch=store.scope["run_epoch"], revision=finding["revision"], action="adopt"))


def seed(store):
    key, body = previous.setup(store, signed=True)
    metric, = store.objects("metric")
    review(store, metric, body["day"])
    return key, metric


def test_new_reading_suspends_adopted_platform_advice_and_pending_proposal(desk, monkeypatch):
    key, metric = seed(desk)
    pending, calls = previous.advice.proposal(desk, monkeypatch)
    assert STATEMENT in calls[0]["已采用经验"]
    command = previous.samples.sample(desk, token="c", clock="00:31", value="4")
    platform_trials.record(desk, key, command)
    assert STATEMENT not in previous.advice.proposal(desk, monkeypatch)[1][0]["已采用经验"]
    with pytest.raises(DraftConflict):
        writing_preferences.update(desk, dict(pending, action="save"))
    platform, = records(desk, "candidate")
    saved, = records(desk, "experience")
    assert not platform["metric_ids"] and STATEMENT not in platform["conclusion"]
    assert saved["status"] == "adopted" and saved["statement"] == STATEMENT
    assert saved["unverified_metric"] and saved["evidence"][0]["id"] == metric["id"]
    with pytest.raises(ValueError, match="已失效"):
        operator_memory.decide(desk, "experience", saved["id"],
                               dict(epoch=desk.scope["run_epoch"], revision=saved["revision"], action="adopt"))
    newer, = [r for r in desk.objects("metric") if r["id"] != metric["id"]]
    review(desk, newer, local_day(desk.policy()[1]))
    current, = records(desk, "candidate")
    assert current["metric_ids"] == [newer["id"]] and current["conclusion"] == STATEMENT
    assert saved in records(desk, "experience")


def test_only_matching_publication_and_basis_retire_a_citation_once(desk):
    _, metric = seed(desk)
    platform, = records(desk, "candidate")
    saved, = records(desk, "experience")
    other = dict(saved, id="other", topic_id="different")
    preference = dict(saved, id="manual", category="长期偏好")
    with desk.workspace.connection() as db:
        for item in (other, preference):
            operator_memory.save(db, desk.scope["business_id"], "experience", item)

    base = {k: v for k, v in metric.items() if k not in ("id", "source")}
    earlier = instant(base["observed_at"]) - timedelta(minutes=1)
    for change in (dict(value=base["value"]), dict(observed_at=earlier.isoformat()), dict(day="2026-01-01"),
                   dict(account_id="other"), dict(window_hours=12), dict(definition="按次数"),
                   dict(content_id="other", publication_key="other"), dict(visibility="private")):
        desk.put("metric", {**base, "value": 2, **change})
    assert records(desk, "candidate") == [platform]
    assert saved in records(desk, "experience")

    # Another import of the same external publication contradicts the cited instant.
    conflict = dict(base, content_id="mirror", value=2)
    desk.put("metric", conflict)
    current, = records(desk, "candidate")
    after = records(desk, "experience")
    assert current["revision"] == platform["revision"] + 1 and not current["metric_ids"]
    assert other in after and preference in after
    assert any(r["id"] == saved["id"] and r["unverified_metric"] for r in after)
    assert saved in records(desk, "experience_version") and platform in records(desk, "candidate_version")
    desk.put("metric", conflict)
    assert records(desk, "experience") == after and records(desk, "candidate") == [current]


def test_an_older_adopted_finding_can_expire_without_removing_the_new_review(desk):
    key, metric = seed(desk)
    platform_trials.record(desk, key, previous.samples.sample(desk, "c", name="关注", value="3"))
    newer, = [m for m in desk.objects("metric") if m["name"] != metric["name"]]
    review(desk, newer, local_day(desk.policy()[1]))
    before = records(desk, "candidate")
    platform_trials.record(desk, key, previous.samples.sample(desk, "d", clock="00:34", value="6"))
    assert records(desk, "candidate") == before
    findings = {r["evidence"][0]["id"]: r for r in records(desk, "experience")}
    assert findings[metric["id"]]["unverified_metric"] and not findings[newer["id"]].get("unverified_metric")


def test_sample_and_review_retirement_commit_together(desk):
    key, metric = seed(desk)
    command = previous.samples.sample(desk, "c", clock="00:31", value="4")
    before = records(desk, "candidate")
    with desk.workspace.connection() as db:
        db.execute("""CREATE TRIGGER refuse_review BEFORE UPDATE ON resources WHEN NEW.kind='experience'
                      BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        platform_trials.record(desk, key, command)
    assert desk.objects("metric") == [metric] and records(desk, "candidate") == before
    assert platform_trials.record(desk, key, previous.samples.check(command)) == {"state": "unconfirmed"}
    with desk.workspace.connection() as db:
        db.execute("DROP TRIGGER refuse_review")
    platform_trials.record(desk, key, command)
    assert records(desk, "experience")[0]["unverified_metric"]


def test_a_new_review_cannot_use_a_superseded_reading_even_if_its_input_omits_the_new_one(desk):
    key, _ = previous.setup(desk, signed=True)
    original, = desk.objects("metric")
    platform_trials.record(desk, key, previous.samples.sample(desk, "c", clock="00:32", value="3"))
    assess(desk, original, local_day(desk.policy()[1]))
    platform, = records(desk, "candidate")
    assert not platform["metric_ids"] and STATEMENT not in platform["conclusion"]
    assert all(r["statement"] != STATEMENT for r in records(desk, "experience"))

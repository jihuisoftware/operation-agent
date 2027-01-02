"""Recording a public work or a measurement cannot attest that the experiment was applied."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import sqlite3
from threading import Barrier

import pytest

from plugins.operations import operator_experiments, operator_memory, platform_trials
from plugins.operations.planning import reviews
from tests.plugins import test_operations_trial_routing as routing

desk = routing.desk


def review(store):
    draft, = platform_trials.drafts(store)
    return draft["application"]


def test_trial_requires_a_separate_decision_and_can_be_withdrawn(desk, monkeypatch):
    key, choice, rows = routing.produce(desk, monkeypatch)

    def comparisons():
        return operator_experiments.evidence_for_review(desk, choice, rows)[0]

    assert not comparisons()
    receipt = routing.report(desk)
    for row in rows:
        if row["content_id"] == key:
            row["publication_key"] = receipt["publication_key"]
    assert not comparisons()
    original = desk.objects("platform_receipt")
    assert review(desk)["state"] == "pending"
    assert review(desk)["variable"] == choice["experiment"]["variable"]
    yes = routing.decision(desk, "applied")
    platform_trials.record(desk, key, routing.decision(desk, "skipped"))
    assert not comparisons() and review(desk)["state"] == "skipped"
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, yes)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    assert comparisons() and review(desk)["state"] == "applied"
    wrong = [dict(r, publication_key="another-post") for r in rows]
    assert not operator_experiments.evidence_for_review(desk, choice, wrong)[0]
    platform_trials.record(desk, key, routing.decision(desk, "withdrawn"))
    assert not comparisons() and review(desk)["state"] == "withdrawn"
    assert desk.objects("platform_receipt") == original
    assert not desk.objects("content_release")


def test_only_one_review_can_win_and_a_stale_login_cannot_confirm(desk, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    pending = routing.decision(desk, "applied")
    routing.generate.login(desk, routing.SITE, account="other")
    assert not review(desk)["can_confirm"]
    routing.generate.login(desk, routing.SITE)
    for change in ({}, {"epoch": True}, {"target_topic": "other"}, {"revision": True},
                   {"choice": "not-sure"}, {"extra": "x"}):
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, dict(pending, **change))
    gate = Barrier(2)
    current = routing.decision(desk, "applied")

    def save(value):
        gate.wait(timeout=10)
        try:
            platform_trials.record(desk, key, dict(current, choice=value))
            return value
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(filter(None, pool.map(save, ["applied", "skipped"])))
    assert winners == [review(desk)["state"]]
    assert winners[0] in ("applied", "skipped")


def two_reviews(store, key, rows, receipt):
    day = date.fromisoformat(receipt["day"])
    for offset in (0, 1):
        observed = (day + timedelta(days=offset)).isoformat()
        data = [dict(r, id=r["id"] + observed, day=observed,
                     publication_key=receipt["publication_key"] if r["content_id"] == key else "control")
                for r in rows]
        choice = routing.find(store, "test")
        comparisons, _ = operator_experiments.evidence_for_review(store, choice, data)
        assert len(comparisons) == 1
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            reviews.retrospective(store, db, observed, [dict(choice, comparisons=comparisons)], data, [])
    return (day + timedelta(days=2)).isoformat()


def test_withdrawal_retires_two_completed_periods_without_rewriting_the_publication(desk, monkeypatch):
    key, _, rows = routing.produce(desk, monkeypatch)
    publication = routing.report(desk)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    later = two_reviews(desk, key, rows, publication)
    assert [trial["id"] for trial in operator_experiments.lessons(desk, later)] == ["test"]
    assert review(desk)["state"] == "applied"
    before = routing.find(desk, "test")
    assert before["guidance"] == "prefer"
    routing.generate.login(desk, routing.SITE, state="logged_out")
    platform_trials.record(desk, key, routing.decision(desk, "withdrawn"))
    assert not operator_experiments.lessons(desk, later)
    now = routing.find(desk, "test")
    assert now["guidance"] == "observe" and not now["observations"]
    assert now["trial_task_id"] == before["trial_task_id"] and now["status"] == before["status"]
    with desk.workspace.connection() as db:
        versions = operator_memory.records(db, desk.scope["business_id"], "experience_version")
        assert any(r.get("observations") == before["observations"] for r in versions)
    routing.generate.login(desk, routing.SITE)
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    assert not operator_experiments.lessons(desk, later)
    assert desk.objects("platform_receipt")[0]["url"] == publication["url"]


@pytest.mark.parametrize("change", ["missing", "different", "dispute"])
def test_untraceable_or_conflicting_work_cannot_be_counted(desk, monkeypatch, change):
    key, choice, rows = routing.produce(desk, monkeypatch)
    receipt = routing.report(desk)
    for row in rows:
        if row["content_id"] == key:
            row["publication_key"] = receipt["publication_key"]
    platform_trials.record(desk, key, routing.decision(desk, "applied"))
    with desk.connection() as db:
        if change == "missing":
            db.execute("DELETE FROM objects WHERE kind='trial_basis'")
        elif change == "different":
            db.execute("UPDATE objects SET data=json_set(data,'$.body','另一篇稿件') WHERE kind='platform_draft'")
        else:
            db.execute("UPDATE objects SET data=json_set(data,'$.web_check.state','different') WHERE kind='platform_receipt'")
    assert not operator_experiments.evidence_for_review(desk, choice, rows)[0]
    draft, = platform_trials.drafts(desk)
    assert not draft.get("application", {}).get("can_confirm")


def test_a_failed_audit_write_rolls_back_the_decision_and_version(desk, monkeypatch):
    key, _, _ = routing.produce(desk, monkeypatch)
    routing.report(desk)
    before = review(desk)
    command = routing.decision(desk, "applied")
    with desk.connection() as db:
        db.execute("""CREATE TRIGGER interrupt_application BEFORE INSERT ON events WHEN NEW.kind='trial_application'
                      BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        platform_trials.record(desk, key, command)
    assert review(desk) == before
    with desk.connection() as db:
        db.execute("DROP TRIGGER interrupt_application")
    platform_trials.record(desk, key, command)
    assert review(desk)["state"] == "applied"


def test_open_plan_tracks_author_changes_without_refreshing_on_an_identical_check(desk, monkeypatch):
    from plugins.operations.planning.revisions import stamp

    routing.produce(desk, monkeypatch)
    routing.report(desk)

    def token():
        return stamp(desk.workspace, desk.scope["business_id"])

    before = token()
    routing.generate.login(desk, routing.SITE)
    assert token() == before
    routing.generate.login(desk, routing.SITE, state="verification")
    assert token() != before
    assert not review(desk)["can_confirm"]
    routing.generate.login(desk, routing.SITE)
    assert token() != before
    assert review(desk)["can_confirm"]


def test_a_trial_needs_the_original_citation_even_with_a_matching_draft_revision(desk, monkeypatch):
    key, _, rows = routing.produce(desk, monkeypatch)
    routing.report(desk)
    command = routing.decision(desk, "applied")
    for change in (dict(epoch=True), dict(revision=True), dict(target_topic="other"), dict(choice="unknown"),
                   dict(choice="withdrawn"), dict(extra="x")):
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, dict(command, **change))
    with desk.connection() as db:
        db.execute("""UPDATE objects SET data=json_set(data,'$.references.experience',json('{}'))
                      WHERE kind='trial_basis'""")
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, command)
    assert not operator_experiments.evidence_for_review(desk, routing.find(desk, "test"), rows)[0]

"""Correct one transcription error without rewriting the original reading or counting it twice."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier

import pytest

from plugins.operations import feedback, operator_memory, platform_trials, writing_preferences
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_advice_evidence as advice
from tests.plugins import test_operations_trial_samples as samples

desk = samples.desk
card = samples.publication.basis.draft


def setup(store, *, signed=False, value="9"):
    key, report = samples.publication.prepare(store, signed=signed)
    platform_trials.record(store, key, report)
    original = samples.sample(store, value=value)
    platform_trials.record(store, key, original)
    return key, original


def correction(store, *, value="0", token="c", index=0):
    current = card(store)
    reading = current["measurements"][index]
    return dict(action="correct_sample", revision=current["revision"], epoch=store.scope["run_epoch"],
                target_topic=store.scope["id"], report_id=token * 32, metric_id=reading["id"],
                report_version=current["sampling"]["corrections"][reading["id"]], value=value, confirmed="yes")


def check(body):
    return dict(samples.check(body), action="correct_sample_status")


def test_correction_preserves_the_instant_and_original_receipt_without_double_counting(desk):
    key, original = setup(desk)
    before, = desk.objects("metric")
    command = correction(desk)
    assert platform_trials.record(desk, key, check(command)) == {"state": "unconfirmed"}
    result = platform_trials.record(desk, key, command)
    assert result == dict(state="recorded", content_id=key, revision=3)
    current, = desk.objects("metric")
    assert current["id"] != before["id"] and current["value"] == 0
    for field in ("account_id", "publication_key", "content_id", "observed_at", "day", "surface",
                  "observation_timezone", "window_hours", "unit", "definition", "name"):
        assert current[field] == before[field]
    assert desk.objects("retired_trial_metric") == [before]
    row, = card(desk)["measurements"]
    assert row["id"] == current["id"] and row["corrections"][0]["before"] == 9
    assert row["corrections"][0]["after"] == 0 and row["corrections"][0]["at"]
    assert platform_trials.record(desk, key, check(command)) == {"state": "recorded"}
    assert platform_trials.record(desk, key, samples.check(command)) == {"state": "conflict"}
    assert platform_trials.record(desk, key, samples.check(original)) == {"state": "conflict"}
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, command)
    with pytest.raises(ValueError, match="同一稿件"):
        platform_trials.record(desk, key, samples.sample(desk, "d", value="9"))
    with desk.connection() as db:
        group, = feedback.readings(db, original["day"]).values()
        assert not group.conflicts and group.valid[key]["value"] == 0


def test_correction_retires_real_daily_comparison_and_the_specific_trial_and_weekly_judgment(desk, monkeypatch):
    key, original = setup(desk, signed=True)
    metric, = desk.objects("metric")
    other = {k: v for k, v in metric.items() if k not in ("id", "source", "publication_key", "candidate_id")}
    desk.put("metric", dict(other, content_id="control", value=4))
    comparison, = feedback.review(desk, original["day"])["suggestions"]
    assert comparison["content_id"] == key
    experiment = advice.trial(desk, "author")
    samples.publication.basis.generate.login(desk, advice.SITE)
    experiment["observations"][-1]["metric_ids"] = [metric["id"]]
    for period in experiment["observations"]:
        period.update(definition=metric["definition"], unit=metric["unit"])
    experiment["experiment"]["metric"] = metric["name"]
    scope = desk.scope
    with desk.workspace.connection() as db:
        operator_memory.save(db, scope["business_id"], "experience", experiment)
        operator_memory.save(db, scope["business_id"], "weekly", dict(id="week", topic_id=scope["id"],
                             day=original["day"], judgment="原判断", metric_ids=[metric["id"]], evidence=[]))
    pending, calls = advice.proposal(desk, monkeypatch)
    assert len(calls[0]["已验证试验"]) == 1
    original_reports = desk.objects("review")
    platform_trials.record(desk, key, correction(desk))
    with desk.workspace.connection() as db:
        records = operator_memory.records(db, scope["business_id"], "experience")
        trial, = [r for r in records if r["id"] == experiment["id"]]
        daily, = [r for r in records if "daily_comparison" in r]
        weekly, = operator_memory.records(db, scope["business_id"], "weekly")
    assert trial["guidance"] == "observe" and trial["observations"][-1]["superseded"]
    assert daily["unverified_metric"] and weekly["superseded"] and weekly["judgment"] == "原判断"
    assert desk.objects("review") == original_reports
    with pytest.raises(DraftConflict):
        writing_preferences.update(desk, dict(pending, action="save"))
    assert not advice.proposal(desk, monkeypatch)[1][0]["已验证试验"]
    # Restoring the number explicitly must not revive a withdrawn decision.
    platform_trials.record(desk, key, correction(desk, value="9", token="d"))
    assert not advice.proposal(desk, monkeypatch)[1][0]["已验证试验"]
    restored, = card(desk)["measurements"]
    assert [step["after"] for step in restored["corrections"]] == [0, 9]


def test_stale_or_out_of_scope_correction_cannot_change_the_observation(desk):
    key, _ = setup(desk)
    command = correction(desk)
    baseline = desk.objects("metric")
    for change in (dict(value="9"), dict(value=True), dict(value=""), dict(value="nan"),
                   dict(value="9007199254740993"), dict(confirmed="no"), dict(report_version="a"*64),
                   dict(target_topic="other"), dict(metric_id="different"), dict(window_hours="12"),
                   dict(day="2026-01-01"), dict(epoch=True), dict(account_id="other")):
        with pytest.raises(ValueError):
            platform_trials.record(desk, key, dict(command, **change))
    assert desk.objects("metric") == baseline and not desk.objects("retired_trial_metric")
    platform_trials.record(desk, key, samples.sample(desk, "d", clock="00:45", value="12"))
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, command)
    platform_trials.record(desk, key, correction(desk))
    with desk.connection() as db:
        group, = feedback.readings(db, baseline[0]["day"]).values()
        assert group.valid[key]["value"] == 12
    assert len(desk.objects("metric")) == 2


@pytest.mark.parametrize("state", ["private", "held", "different", "removed"])
def test_ineligible_or_inconsistent_rows_are_never_made_public_by_correction(desk, state):
    key, _ = setup(desk)
    command = correction(desk)
    with desk.connection() as db:
        if state == "held":
            db.execute("""UPDATE objects SET data=json_set(data,'$.web_check',json('{"state":"different"}'))
                          WHERE kind='platform_receipt'""")
        elif state == "private":
            db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE kind='metric'")
        elif state == "different":
            db.execute("UPDATE objects SET data=json_set(data,'$.value',42) WHERE kind='metric'")
        else:
            db.execute("DELETE FROM objects WHERE kind='metric'")
    assert not card(desk)["sampling"].get("corrections")
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, command)
    assert not desk.objects("retired_trial_metric")


def test_failed_receipt_keeps_the_original_metric_active(desk):
    key, _ = setup(desk)
    command = correction(desk)
    before = desk.objects("metric")
    with desk.connection() as db:
        db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON objects WHEN NEW.kind='trial_sample_receipt'
                      BEGIN SELECT RAISE(ABORT,'登记中断'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="登记中断"):
        platform_trials.record(desk, key, command)
    assert desk.objects("metric") == before and not desk.objects("retired_trial_metric")
    assert platform_trials.record(desk, key, check(command)) == {"state": "unconfirmed"}
    assert card(desk)["revision"] == 2


def test_two_windows_cannot_both_correct_the_same_version(desk):
    key, _ = setup(desk)
    commands = [correction(desk, token=token, value=value) for token, value in (("c", "11"), ("d", "13"))]
    gate = Barrier(2)

    def attempt(command):
        gate.wait(timeout=5)
        try:
            platform_trials.record(desk, key, command)
        except ValueError:
            return None
        return command

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, = [item for item in pool.map(attempt, commands) if item]
    saved, = desk.objects("metric")
    assert saved["value"] == float(winner["value"])
    assert len(desk.objects("retired_trial_metric")) == 1
    assert platform_trials.record(desk, key, check(winner)) == {"state": "recorded"}
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_correction_retires_platform_review_even_when_the_user_had_adopted_it(desk, monkeypatch):
    key, _ = setup(desk, signed=True)
    metric, = desk.objects("metric")
    business = desk.scope["business_id"]
    statement = "标题先用问题引出复盘"
    finding = operator_memory.observation(desk, "平台特点", statement, [metric], advice.SITE, [], "prior")
    finding.update(status="adopted", candidate_id=metric["candidate_id"])
    with desk.workspace.connection() as db:
        platform, = operator_memory.records(db, business, "candidate")
        platform.update(metric_ids=[metric["id"]], conclusion=statement)
        operator_memory.save(db, business, "candidate", platform)
        operator_memory.save(db, business, "experience", finding)
    assert statement in advice.proposal(desk, monkeypatch)[1][0]["已采用经验"]
    platform_trials.record(desk, key, correction(desk))
    assert statement not in advice.proposal(desk, monkeypatch)[1][0]["已采用经验"]
    with desk.workspace.connection() as db:
        current, = operator_memory.records(db, business, "candidate")
        saved, = operator_memory.records(db, business, "experience")
    assert current["status"] == "trial" and current["metric_ids"] == []
    assert statement not in current["conclusion"] and "更正" in current["conclusion"]
    assert saved["status"] == "adopted" and saved["unverified_metric"]
    assert saved["statement"] == statement


def test_correction_is_unavailable_after_the_signed_account_binding_changed(desk):
    key, _ = setup(desk, signed=True)
    command = correction(desk)
    with desk.connection() as db:
        db.execute("""UPDATE objects SET data=json_set(data,'$.account_id','other')
                      WHERE kind IN ('metric','platform_receipt')""")
    assert not card(desk)["sampling"].get("corrections")
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, command)
    assert not desk.objects("retired_trial_metric")


def test_independent_same_instant_readings_keep_their_own_values_and_conflict_rules(desk):
    key, original = setup(desk)
    point, = desk.objects("metric")
    imported = {field: value for field, value in point.items() if field != "id"}
    other = desk.put("metric", dict(imported, value=4, origin="import", content_id="other-copy"))

    def readings():
        with desk.connection() as db:
            group, = feedback.readings(db, original["day"]).values()
            return group

    assert readings().conflicts == 1
    platform_trials.record(desk, key, correction(desk, value="6"))
    assert readings().conflicts == 1 and not readings().valid
    platform_trials.record(desk, key, correction(desk, value="4", token="d"))
    assert len(readings().valid) == 1 and not readings().conflicts
    assert next(row for row in desk.objects("metric") if row["id"] == other)["value"] == 4


def test_date_only_correction_retains_precision_and_cannot_replay_after_a_policy_change(desk):
    key, _ = samples.setup(desk)
    request = samples.sample(desk, value="8", clock="", surface="", clock_day="", clock_zone="")
    platform_trials.record(desk, key, request)
    shown = correction(desk)
    version, policy = desk.policy()
    desk.configure(dict(policy, timezone="UTC"), version)
    with pytest.raises(ValueError, match="刷新"):
        platform_trials.record(desk, key, shown)
    platform_trials.record(desk, key, correction(desk))
    point, = desk.objects("metric")
    assert point["value"] == 0 and point["observation_timezone"] == "Asia/Shanghai"
    assert not {"surface", "observed_at"}.intersection(point)
    assert point["day"] == request["day"]

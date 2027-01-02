"""Trial observations keep the business day, exact instant and write receipt distinct."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from threading import Barrier

import pytest

from plugins.operations import platform_trials
from plugins.operations.policy import local_day
from tests.plugins import test_operations_trial_publication as publication

desk = publication.desk


def setup(store, *, zone="Asia/Shanghai"):
    version, policy = store.policy()
    store.configure(dict(policy, timezone=zone), version)
    key, report = publication.prepare(store)
    platform_trials.record(store, key, report)
    return key, report


def sample(store, token="b", **changes):
    row = publication.basis.draft(store)
    view = row["sampling"]
    assert view["today"] == local_day(store.policy()[1]) and view["timezone"] == store.policy()[1]["timezone"]
    body = dict(action="sample", revision=row["revision"], epoch=store.scope["run_epoch"], target_topic=store.scope["id"],
                report_version=view["version"], report_id=token * 32, day=row["publication_day"],
                name="咨询", unit="人", definition="按人去重", value="0", window_hours="24",
                surface="web", clock="00:30", clock_day=row["publication_day"], clock_zone=view["timezone"])
    return dict(body, **changes)


def check(body):
    return dict(publication.check(body), action="sample_status")


def test_converted_local_time_and_same_instant_in_topic_zone_only_count_once(desk):
    key, report = setup(desk)
    day = report["published_day"]
    prior = str(date.fromisoformat(day) - timedelta(days=1))
    body = sample(desk, clock_day=prior, clock="16:30", clock_zone="UTC")
    assert platform_trials.record(desk, key, check(body)) == {"state": "unconfirmed"}
    receipt = platform_trials.record(desk, key, body)
    assert receipt["revision"] == 2 and receipt["state"] == "recorded"
    point, = desk.objects("metric")
    assert point["day"] == day and point["observed_at"] == prior + "T16:30:00Z"
    assert point["value"] == 0 and point["surface"] == "web" and point["account_id"] == "author"
    with pytest.raises(ValueError, match="同一稿件"):
        platform_trials.record(desk, key, sample(desk, "c", value="3"))
    assert len(desk.objects("metric")) == 1
    latest = sample(desk, "d", clock="00:31", value="3")
    platform_trials.record(desk, key, latest)
    assert platform_trials.record(desk, key, check(body)) == {"state": "recorded"}
    assert platform_trials.record(desk, key, check(latest)) == {"state": "recorded"}
    assert platform_trials.record(desk, key, publication.check(report)) == {"state": "recorded"}
    current = publication.basis.draft(desk)
    assert [m["value"] for m in current["measurements"]] == [0, 3]
    assert all(m["observation_timezone"] == "Asia/Shanghai" for m in current["measurements"])
    assert body["report_id"] not in json.dumps(current)


def test_date_only_never_manufactures_a_time_or_a_surface(desk):
    key, _ = setup(desk)
    body = sample(desk, surface="", clock="", clock_day="", clock_zone="")
    platform_trials.record(desk, key, body)
    item, = desk.objects("metric")
    assert not {"observed_at", "surface"}.intersection(item)
    assert platform_trials.record(desk, key, check(body)) == {"state": "recorded"}


@pytest.mark.parametrize("change", [
    {"clock": "25:00"}, {"surface": ""}, {"surface": "device-id"}, {"clock": ""},
    {"clock_zone": "Missing/Zone"}, {"clock_zone": "../UTC"}, {"clock_day": "2026-02-30"},
    {"observed_at": "2026-01-02T03:00:00Z"}, {"account_id": "elsewhere"},
    {"day": "2099-01-01"}, {"value": "nan"}, {"value": True}, {"value": None},
    {"value": "9007199254740993"}, {"report_version": "0" * 64}, {"action": "measure"},
])
def test_bad_or_unreviewed_inputs_never_consume_a_receipt(desk, change):
    key, _ = setup(desk)
    body = sample(desk, **change)
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, body)
    assert not desk.objects("metric")
    assert platform_trials.record(desk, key, check(body)) == {"state": "unconfirmed"}


@pytest.mark.parametrize(("day", "clock"), [("2026-03-08", "02:10"), ("2026-11-01", "01:20")])
def test_nonexistent_and_ambiguous_minutes_are_not_silently_shifted(desk, day, clock):
    key, _ = setup(desk)
    body = sample(desk, clock_zone="America/New_York", clock_day=day, clock=clock)
    with pytest.raises(ValueError, match="歧义|不存在"):
        platform_trials.record(desk, key, body)
    assert not desk.objects("metric")


def test_cross_day_mismatch_and_later_timezone_changes_do_not_reassign_a_sample(desk):
    key, _ = setup(desk)
    wrong = sample(desk, clock="18:00", clock_zone="UTC")
    with pytest.raises(ValueError, match="观察日期"):
        platform_trials.record(desk, key, wrong)
    body = sample(desk)
    version, policy = desk.policy()
    desk.configure(dict(policy, timezone="UTC"), version)
    with pytest.raises(ValueError, match="刷新"):
        platform_trials.record(desk, key, body)
    assert not desk.objects("metric")
    fresh = sample(desk)
    platform_trials.record(desk, key, fresh)
    desk.configure(policy, version + 1)
    row = publication.basis.draft(desk)
    assert row["measurements"][0]["observation_timezone"] == "UTC"
    assert row["sampling"]["timezone"] == "Asia/Shanghai"


def test_lost_reply_lookup_never_writes_or_returns_another_request(desk):
    key, _ = setup(desk)
    command = sample(desk)
    platform_trials.record(desk, key, command)
    before = desk.objects("metric")
    assert platform_trials.record(desk, key, check(command)) == {"state": "recorded"}
    assert platform_trials.record(desk, key, dict(check(command), report_version="f"*64)) == {"state": "conflict"}
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, dict(check(command), target_topic="changed"))
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, dict(check(command), value="999"))
    with pytest.raises(ValueError):
        platform_trials.record(desk, key, dict(sample(desk), clock="00:45"))
    assert before == desk.objects("metric")
    with desk.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone()


def test_racing_samples_are_serialized_with_their_receipts(desk):
    key, _ = setup(desk)
    commands = [sample(desk, letter, value=str(i)) for i, letter in enumerate("bc")]
    gate = Barrier(2)

    def send(command):
        gate.wait(timeout=5)
        try:
            platform_trials.record(desk, key, command)
        except ValueError:
            return None
        return command

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, = [saved for saved in pool.map(send, commands) if saved]
    assert platform_trials.record(desk, key, check(winner)) == {"state": "recorded"}
    point, = desk.objects("metric")
    assert point["value"] == float(winner["value"])
    assert len(publication.basis.draft(desk)["measurements"]) == 1


def test_original_publication_zone_still_bounds_the_earliest_possible_reading(desk):
    key, _ = setup(desk, zone="America/Los_Angeles")
    version, policy = desk.policy()
    desk.configure(dict(policy, timezone="Asia/Shanghai"), version)
    early = sample(desk, clock="00:10")
    with pytest.raises(ValueError, match="早于"):
        platform_trials.record(desk, key, early)
    assert not desk.objects("metric")
    assert platform_trials.record(desk, key, sample(desk, clock="23:00"))["state"] == "recorded"


def test_future_minute_is_not_rounded_back_or_charged(desk, monkeypatch):
    from datetime import UTC, datetime as Clock
    from plugins.operations import trial_samples

    class Noon(Clock):
        @classmethod
        def now(cls, tz=None):
            return Clock.fromisoformat(today + "T12:00:00+00:00").astimezone(tz)

    key, _ = setup(desk, zone="UTC")
    today = Clock.now(UTC).date().isoformat()
    monkeypatch.setattr(trial_samples, "datetime", Noon)
    later = sample(desk, day=today, clock_day=today, clock="12:01")
    with pytest.raises(ValueError, match="不能晚于"):
        platform_trials.record(desk, key, later)
    assert not desk.objects("metric") and not desk.objects("trial_sample_receipt")


@pytest.mark.parametrize("reason", ["draft", "metric", "receipt"])
def test_missing_metric_or_replaced_draft_is_not_a_successful_recovery(desk, reason):
    key, _ = setup(desk)
    body = sample(desk)
    platform_trials.record(desk, key, body)
    with desk.connection() as db:
        if reason == "draft":
            db.execute("UPDATE objects SET data=json_set(data,'$.title','已替换') WHERE id=?", (key,))
        elif reason == "metric":
            db.execute("DELETE FROM objects WHERE kind='metric'")
        else:
            db.execute("UPDATE objects SET data=json_set(data,'$.measurements',json('[]')) WHERE kind='platform_receipt'")
    assert platform_trials.record(desk, key, check(body)) == {"state": "conflict"}


def test_disputed_reading_keeps_the_observation_zone_when_rebuilt_without_the_local_receipt(desk, tmp_path, monkeypatch):
    from plugins.operations import portable_trials, trial_web_check
    from plugins.operations.policy import now_iso
    from plugins.operations.store import encoded
    from tests.plugins.test_operations_portable_assets import workspace

    version, policy = desk.policy()
    policy.update(enabled=True, topic="走访", goal="核对采访")
    policy["modules"]["research"] = True
    desk.configure(policy, version)
    key, report = setup(desk)
    version, policy = desk.policy()
    desk.configure(dict(policy, timezone="America/New_York"), version)
    command = sample(desk, clock="12:00")
    platform_trials.record(desk, key, command)
    with desk.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        url = report["url"]
        decision = dict(trial=trial_web_check.binding(db, url), digest="0" * 64, observed=now_iso())
        trial_web_check.compare(desk, db, url, decision)
    assert platform_trials.record(desk, key, check(command)) == {"state": "recorded"}
    point, = desk.objects("metric")
    assert point["visibility"] == "trial_disputed"
    rows = [dict(id=point.pop("id"), kind="metric", data=point)]
    with desk.connection() as db:
        topic = dict(objects=rows, **portable_trials.capture(db, rows))
    portable_trials.verify(topic, 4)
    assert command["report_id"] not in str(topic)
    other = workspace(tmp_path / "import", monkeypatch).store()
    with other.connection() as db:
        db.execute("INSERT INTO objects VALUES (?,'metric',?,?)", (rows[0]["id"], encoded(point), now_iso()))
        portable_trials.rebuild(db, topic)
    restored = publication.basis.draft(other)
    assert "sampling" not in restored and "reporting" not in restored
    saved, = restored["measurements"]
    assert saved["observation_timezone"] == "America/New_York"
    assert saved["observed_at"] == point["observed_at"] and saved["value"] == 0
    assert not other.objects("trial_sample_receipt")

"""Public operating measurements bound to one publication, distinct from web inventory."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import sqlite3
from zoneinfo import ZoneInfo

import pytest
from starlette.testclient import TestClient

from plugins.operations import service, topic_feedback
from plugins.operations.metric_basis import publication_key
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_publication_metrics as web

topic = web.topic


def reading(view, **changes):
    return {
        "key": view["key"], "day": view["today"], "time": "", "name": "有效咨询",
        "definition": "询问并按访客去重", "unit": "次", "window_hours": 24, "value": 0, **changes,
    }


def date_publication(topic, action, day, issued_at="00:00"):
    zone = ZoneInfo(topic.policy()[1]["timezone"])
    stamp = datetime.fromisoformat(day + "T" + issued_at).replace(tzinfo=zone)
    with topic.connection() as db:
        db.execute("UPDATE actions SET day=?,created=? WHERE id=?", (day, stamp.isoformat(), action))
        db.execute("UPDATE write_permits SET consumed=? WHERE operation='publish.post'", (stamp.timestamp(),))


def test_private_entry_from_a_verified_release_binds_the_post_without_sending_anything(topic):
    from hermes_cli import web_server

    key = web.publish(topic)
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    root = "/api/plugins/operations/content/publications/" + key
    with TestClient(web_server.app) as client:
        path = root + "/metrics"
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        detail = client.get(root, params=scope).json()
        response = client.get(path, params=scope)
        assert response.status_code == 200
        view = response.json()
        assert view["key"] == detail["measurement_key"]
        assert view["items"] == [] and view["timezone"] and view["day"] <= view["today"]
        assert "account_id" not in response.text and web.writes.NOTE not in response.text
        body = reading(view)
        assert client.post(path + "/check", params=scope, json=body).json()["state"] == "missing"
        assert not topic.objects("metric")
        for extra in (dict(content_id="another"), dict(account_id="me"), dict(publication_id=web.writes.NOTE),
                      dict(surface="web"), dict(visibility="public"), dict(observed_at="2025-01-01")):
            assert client.post(path, params=scope, json={**body, **extra}).status_code == 400
        assert client.post(path, params=scope, json={**body, "key": "old"}).status_code == 409
        assert client.post(path, params={**scope, "topic_id": "foreign"}, json=body).status_code == 404
        assert client.post(path, params=scope, json=body).json()["state"] == "saved"
        for suffix in ("/check", ""):
            assert client.post(path + suffix, params=scope, json=body).json()["state"] == "recorded"
        assert client.post(path, params=scope, json={**body, "value": 9}).status_code == 409
        assert client.get(path, params=scope).json()["items"][0]["value"] == 0

    fresh = Workspaces().store()
    row, = fresh.objects("metric")
    assert (row["account_id"], row["platform"], row["content_id"]) == ("me", "xiaohongshu", "approved")
    assert row["publication_key"] == publication_key(web.writes.NOTE)
    assert row["action_id"] == key
    assert "observed_at" not in row and "surface" not in row and "key" not in row
    article, = topic_feedback.catalog(fresh)["items"]
    assert article["metrics"][0]["value"] == 0 and article["metrics"][0]["window_hours"] == 24
    assert not web.detail(fresh, key)["samples"]
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM objects WHERE kind='topic_feedback'").fetchone()

def test_concurrent_manual_measurement_recovers_from_a_lost_reply_without_a_second_insert(topic):
    from plugins.operations import publication_measurements as measurements
    from plugins.operations.writing_drafts import DraftConflict

    action = web.publish(topic)
    view = measurements.catalog(topic, action)
    values = reading(view, value=7.5)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: measurements.save(Workspaces().store(), action, values), range(2)))
    assert sorted(result["state"] for result in replies) == ["recorded", "saved"]
    assert measurements.check(Workspaces().store(), action, values)["state"] == "recorded"
    with pytest.raises(DraftConflict, match="同一"):
        measurements.save(topic, action, {**values, "value": 8})
    assert len(topic.objects("metric")) == 1
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM metric_review_due").fetchone()


def test_stale_subjects_unknown_authors_and_bad_input_cannot_create_observations(topic):
    from plugins.operations import login_status, publication_measurements as measurements
    from plugins.operations.writing_drafts import DraftConflict

    action = web.publish(topic)
    view = measurements.catalog(topic, action)
    payload = reading(view)
    tomorrow = (date.fromisoformat(view["today"]) + timedelta(days=1)).isoformat()
    for invalid in (
        dict(value=True), dict(value=float("inf")), dict(value=None), dict(value="3"), dict(unit=[]),
        dict(day="2000-01-01"), dict(day=tomorrow), dict(day="2026-02-30"), dict(time="25:00"),
        dict(window_hours=None), dict(window_hours=True), dict(window_hours=0), dict(window_hours=1.2),
        dict(definition="   "), dict(name="x" * 201), dict(publication_key="forged"), dict(day=42),
    ):
        with pytest.raises(ValueError):
            measurements.save(topic, action, {**payload, **invalid})
    login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state="logged_out"))
    with pytest.raises(DraftConflict):
        measurements.catalog(topic, action)
    login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
    with pytest.raises(DraftConflict):
        measurements.save(topic, action, payload)
    renewed = reading(measurements.catalog(topic, action))
    with topic.connection() as db:
        db.execute("UPDATE actions SET data=json_set(data,'$.content.body','另一个版本') WHERE id=?", (action,))
    with pytest.raises(DraftConflict):
        measurements.save(topic, action, renewed)
    with topic.connection() as db:
        db.execute("UPDATE actions SET state='submitted' WHERE id=?", (action,))
    with pytest.raises(DraftConflict):
        measurements.catalog(topic, action)
    assert not topic.objects("metric")


def test_newer_samples_recheck_existing_advice_but_do_not_change_approved_work(topic):
    from plugins.operations import publication_measurements as measurements
    from plugins.operations.writing_drafts import DraftConflict

    action = web.publish(topic)
    day = (date.fromisoformat(measurements.catalog(topic, action)["today"]) - timedelta(days=1)).isoformat()
    date_publication(topic, action, day)
    view = measurements.catalog(topic, action)
    earlier = reading(view, day=day, time="11:00")
    old_id = service.add_record(topic, "metric", dict(
        id="imported", day=day, name=earlier["name"], definition=earlier["definition"], unit="次",
        value=0, window_hours=24, content_id="approved", account_id="me", platform="xiaohongshu",
        observed_at=day + "T11:00:00+08:00", source="原稿导入", publication_id=web.writes.NOTE,
    ))
    assert measurements.save(topic, action, earlier)["state"] == "recorded"
    with pytest.raises(DraftConflict):
        measurements.save(topic, action, {**earlier, "value": 2})
    business = topic.scope["business_id"]
    weekly = dict(id="week", metric_ids=[old_id], topic_id=topic.scope["id"], day=day, evidence=[])
    with topic.connection() as db:
        db.execute("INSERT INTO directory.resources VALUES (?,'weekly','week',?,?)",
                   (business, json.dumps(weekly), day))
        original = db.execute("SELECT data FROM objects WHERE kind='content_release'").fetchone()[0]
    assert measurements.save(topic, action, {**earlier, "time": "15:00", "value": 3})["state"] == "saved"
    middle = {**earlier, "time": "14:00", "value": 4}
    assert measurements.save(topic, action, middle) == {"state": "saved", "later_sample": True}
    assert measurements.check(topic, action, middle) == {"state": "recorded", "later_sample": True}
    metric, = measurements.catalog(topic, action)["items"]
    assert metric["value"] == 3 and metric["observed_at"] == day + "T07:00:00Z"
    assert len(topic.objects("metric")) == 3
    with topic.connection() as db:
        assert json.loads(db.execute("SELECT data FROM directory.resources WHERE kind='weekly'").fetchone()[0])["superseded"]
        assert db.execute("SELECT data FROM objects WHERE kind='content_release'").fetchone()[0] == original

def test_separate_web_counters_and_older_publications_remain_available(topic):
    from plugins.operations import publication_measurements as measurements
    from tests.plugins.test_operations_topic_feedback import publish

    action = web.publish(topic)
    command = web.claim(topic, action)
    web.ack(topic, command, web.receipt(counts={"likes": 7}))
    original = web.detail(topic, action)["samples"]
    assert measurements.catalog(topic, action)["items"] == []
    for index in range(16):
        publish(topic, key="later-" + str(index))
    with topic.connection() as db:
        db.execute("UPDATE actions SET created='2020-01-01T00:00:00Z' WHERE id=?", (action,))
    assert all(item["origin"]["action_id"] != action for item in topic_feedback.catalog(topic)["items"])
    view = measurements.catalog(topic, action)
    measurements.save(topic, action, reading(view, name="点赞", definition="发布后新增点赞", value=4))
    assert measurements.catalog(topic, action)["items"][0]["value"] == 4
    assert web.detail(topic, action)["samples"] == original


def test_time_zone_gaps_and_ambiguous_times_are_not_guessed(topic):
    from plugins.operations import publication_measurements as measurements

    action = web.publish(topic)
    version, policy = topic.policy()
    topic.configure({**policy, "timezone": "America/New_York"}, version)
    date_publication(topic, action, "2025-01-01")
    view = measurements.catalog(topic, action)
    for day, clock in (("2025-03-09", "02:15"), ("2025-11-02", "01:15")):
        with pytest.raises(ValueError, match="主题时区"):
            measurements.save(topic, action, reading(view, day=day, time=clock))
    measurements.save(topic, action, reading(view, day="2025-03-09", time="03:15"))
    sample, = topic.objects("metric")
    assert sample["observed_at"] == "2025-03-09T07:15:00Z"


def test_failed_advice_retirement_rolls_back_the_metric_and_leaves_no_receipt(topic):
    from plugins.operations import publication_measurements as measurements

    action = web.publish(topic)
    payload = reading(measurements.catalog(topic, action))
    with topic.connection() as db:
        db.execute("""CREATE TRIGGER reject_review BEFORE DELETE ON metric_review_due
                      BEGIN SELECT RAISE(ABORT,'interrupted review'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted review"):
        measurements.save(topic, action, payload)
    assert not topic.objects("metric")
    assert measurements.check(Workspaces().store(), action, payload)["state"] == "missing"

def test_business_restore_keeps_the_reading_without_restoring_publication_authority(topic, tmp_path):
    from plugins.operations import publication_measurements as measurements
    from plugins.operations.writing_drafts import DraftConflict
    from tests.plugins.test_operations_portable_effects import transfer

    action = web.publish(topic)
    sample = reading(measurements.catalog(topic, action))
    measurements.save(topic, action, sample)
    target, _ = transfer(tmp_path, topic)
    restored = target.store(topic.scope["business_id"], topic.scope["id"])
    copied, = restored.objects("metric")
    assert copied["action_id"] == action and copied["value"] == 0
    assert copied["publication_key"] == publication_key(web.writes.NOTE)
    with pytest.raises(DraftConflict):
        measurements.save(restored, action, sample)
    with restored.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM commands").fetchone()

@pytest.mark.parametrize("issue", ["same-manuscript", "same-post", "disputed"])
def test_incompatible_attribution_prevents_manual_imports(topic, issue):
    from plugins.operations import publication_measurements as measurements
    from plugins.operations.writing_drafts import DraftConflict

    action = web.publish(topic)
    sample = reading(measurements.catalog(topic, action))
    if issue == "disputed":
        topic.put("platform_receipt", {
            "platform": "xiaohongshu", "content_id": "other", "publication_key": publication_key(web.writes.NOTE),
            "web_check": {"state": "different", "disputes": ["text"], "isolated": True},
        }, "receipt:other")
    else:
        service.add_record(topic, "metric", dict(
            id="unrelated", day=sample["day"], platform="xiaohongshu", account_id="me", value=0,
            name=sample["name"], definition=sample["definition"], unit="次", window_hours=24, source="登记",
            content_id="approved" if issue == "same-manuscript" else "other",
            publication_id=web.writes.NOTE if issue == "same-post" else "b" * 24,
        ))
    before = topic.objects("metric")
    with pytest.raises(DraftConflict):
        measurements.save(topic, action, sample)
    assert topic.objects("metric") == before
    assert not measurements.catalog(topic, action)["items"]

def test_scheduled_day_cannot_backdate_observations_before_a_cross_midnight_submission(topic):
    from plugins.operations import publication_measurements as measurements

    action = web.publish(topic)
    date_publication(topic, action, "2025-12-29", issued_at="00:12:24")
    with topic.connection() as db:
        db.execute("UPDATE actions SET day='2025-12-28' WHERE id=?", (action,))
    view = measurements.catalog(topic, action)
    assert (view["day"], view["earliest_time"]) == ("2025-12-29", "00:12")
    with pytest.raises(ValueError, match="观察日期"):
        measurements.save(topic, action, reading(view, day="2025-12-28", time="23:50"))
    with pytest.raises(ValueError, match="早于"):
        measurements.save(topic, action, reading(view, day="2025-12-29", time="00:11"))
    assert measurements.save(topic, action, reading(view, day="2025-12-29", time="00:12"))["state"] == "saved"

"""Review a closed publication week without renewing its goal or changing plan history."""
from datetime import UTC, date, datetime, timedelta
import json
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, operating_goals, operator_plan, publication_measurements, service
from plugins.operations.policy import local_day
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.test_operations_publication_measurements import date_publication, reading
from tests.plugins.test_operations_topic_feedback import publish
from tests.plugins.test_operations_weekly_measurements import ROOT, TARGET, goal

topic = web.topic


def configure(store, day, revision, metric):
    with patch.object(operating_goals, "local_day", return_value=day):
        return operating_goals.revise(store, goal(store, revision, metric))


def sunday(store):
    today = date.fromisoformat(local_day(store.policy()[1]))
    return (today - timedelta(days=today.isoweekday())).isoformat()


def test_previous_week_accepts_a_later_sample_without_reopening_expired_goals(topic):
    from hermes_cli import web_server

    action = web.publish(topic)
    last = sunday(topic)
    date_publication(topic, action, last)
    configure(topic, last, 0, dict(TARGET, name="更早口径"))
    chosen = configure(topic, last, 1, TARGET)
    today = local_day(topic.policy()[1])
    assert "review_metric" not in operating_goals.context(topic, today)
    this_week = dict(TARGET, name="本周新指标", window_hours=48)
    current = operating_goals.revise(topic, goal(topic, 2, this_week))
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    page = ROOT + "/operator"
    path = ROOT + "/content/publications/" + action + "/metrics"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        before = client.get(page, params=scope).json()
        group, = before["measurement_history"]
        assert group["revision"] == chosen["revision"] and group["metric"] == TARGET
        assert group["week_end"] == last and group["today"] == today
        assert group["pending"] == 1 and group["items"][0]["action_id"] == action
        assert "due" not in group and not before.get("measurement_reviews")
        assert "account_id" not in str(group) and "公开正文" not in str(group)
        view = client.get(path, params=scope).json()
        assert "review_metric" not in view
        assert view["publication_week"]["metric"] == TARGET
        assert view["publication_week"]["week_end"] == last
        since = dict(scope, since=before["snapshot_version"])
        assert client.get(page, params=since).json() == {"unchanged": True}

        response = client.post(path, params=scope, json=reading(view, day=today, value=0))
        assert response.status_code == 200 and response.json()["state"] == "saved"
        after = client.get(page, params=since).json()
        resolved, = after["measurement_history"]
        assert resolved["recorded"] == 1 and resolved["pending"] == 0
        entry, = resolved["items"]
        assert entry["state"] == "recorded" and entry["observed_day"] == today and entry["value"] == 0
        assert not after.get("measurement_reviews")
        assert after["objectives"] == current
        assert not client.get(page, params=dict(scope, day=today)).json().get("measurement_history")
        assert "measurement_history" not in operator_plan.snapshot(topic.workspace, scope["business_id"], card_only=True)
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM operator_tasks").fetchone()
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM objects WHERE kind='topic_feedback'").fetchone()


def test_cleared_last_revision_is_authoritative_even_if_an_earlier_version_was_configured(topic):
    from plugins.operations.dashboard.operator_api import overview

    action = web.publish(topic)
    last = sunday(topic)
    date_publication(topic, action, last)
    configure(topic, last, 0, TARGET)
    configure(topic, last, 1, None)
    operating_goals.revise(topic, goal(topic, 2, TARGET))
    assert not overview().get("measurement_history")
    assert not overview(day=last).get("measurement_history")
    view = publication_measurements.catalog(topic, action)
    assert "publication_week" not in view and "review_metric" not in view

def test_selected_week_resolves_only_its_cohort_through_today(topic):
    from plugins.operations.dashboard import operator_api

    action = web.publish(topic)
    last = "2024-12-29"
    date_publication(topic, action, last, "18:12")
    configure(topic, "2024-12-24", 0, TARGET)
    configure(topic, "2025-01-03", 1, dict(TARGET, window_hours=48))
    configure(topic, sunday(topic), 2, dict(TARGET, name="另一期"))
    assert not operator_api.overview()["measurement_history"]

    def add(key, value, day, time, **fields):
        sample = dict(id=key, day=day, value=value, content_id="approved", platform="xiaohongshu",
                      account_id="me", name=TARGET["name"], definition=TARGET["definition"], unit="次",
                      source="离线补录", window_hours=24, publication_id=web.writes.NOTE,
                      observed_at=day + "T" + time + ":00+08:00")
        service.add_record(topic, "metric", {**sample, **fields})

    add("before", 4, last, "18:00")
    add("elsewhere", 7, "2025-01-04", "09:00", account_id="other")
    add("other-post", 9, "2025-01-04", "09:00", publication_id="e" * 24)
    add("other-action", 11, "2025-01-04", "13:00", action_id="another-release")
    add("private", 50, "2025-01-05", "11:00", visibility="internal")
    add("new-window", 8, "2025-01-04", "13:00", window_hours=48)
    add("future", 99, "2099-01-01", "08:00")
    add("debug", 85, "2025-01-04", "06:00", debug_id="trial")

    def group():
        result = operator_api.overview(day="2024-12-23")
        assert not result["objectives"] and not result.get("measurement_reviews")
        selected, = result["measurement_history"]
        assert selected["week_end"] == last and selected["revision"] == 1
        return selected

    assert group()["items"][0]["state"] == "missing"
    add("zero", 0, "2024-12-31", "09:00")
    add("tie", 1, "2024-12-31", "09:00")
    assert group()["items"][0]["state"] == "conflict"
    add("latest", 2, "2025-01-01", "13:01")
    add("older", 8, "2024-12-31", "23:59")
    selected = group()
    row, = selected["items"]
    assert row["state"] == "recorded" and row["observed_day"] == "2025-01-01" and row["value"] == 2
    assert not operator_api.overview(day="2025-01-05")["measurement_history"]
    assert publication_measurements.catalog(topic, action)["publication_week"]["metric"] == TARGET
    assert not topic.objects("topic_feedback")


def test_ending_the_business_or_losing_the_account_hides_last_weeks_posts(topic):
    from plugins.operations.dashboard import operator_api

    action = web.publish(topic)
    last = sunday(topic)
    date_publication(topic, action, last)
    configure(topic, last, 0, TARGET)
    before = operator_api.overview()
    assert before["measurement_history"][0]["pending"] == 1
    login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state="logged_out"))
    masked = operator_api.overview(since=before["snapshot_version"])
    group, = masked["measurement_history"]
    assert group["unavailable"] and "items" not in group and "pending" not in group
    assert action not in json.dumps(group)
    directory = topic.workspace
    directory.create("另一业务")
    old = operator_plan.snapshot(directory, topic.scope["business_id"])
    assert not old["active"] and not old["measurement_history"]

def test_review_work_scales_with_the_published_cohort_not_unrelated_readings(topic, record_property):
    from plugins.operations import publication_subject, weekly_measurements

    action = web.publish(topic)
    date_publication(topic, action, "2024-01-01")
    policy = topic.policy()[1]
    with topic.connection() as db:
        posts = publication_subject.in_period(topic, db, "2024-01-01", "2024-01-07")
        articles = {row["article"]: row for row in posts}
        metric = dict(day="2025-02-28", account_id="me", content_id="approved", platform="xiaohongshu",
                      name=TARGET["name"], definition=TARGET["definition"], unit="次", window_hours=24, value=0)
        db.execute("INSERT INTO objects VALUES ('original','metric',?,'2025-03-01')", (json.dumps(metric),))

        def measure():
            steps = 0

            def step():
                nonlocal steps
                steps += 1
                return 0

            db.set_progress_handler(step, 1)
            try:
                data = weekly_measurements._observations(db, articles, "2025-03-01", TARGET, policy["timezone"])
            finally:
                db.set_progress_handler(None, 0)
            return data, steps

        expected, small = measure()
        assert expected["approved"].row["value"] == 0
        db.executemany("""INSERT INTO objects VALUES (?,'metric',json_set(?,'$.content_id',?), '2025-03-01')""",
                       ((f"other-{i}", json.dumps(metric), str(i)) for i in range(5000)))
        actual, large = measure()
        assert actual == expected
        record_property("sqlite_vm_steps", json.dumps({"before": small, "after": large}))
        assert large <= small * 3, (small, large)

def test_shared_goals_do_not_mix_publication_weeks_across_a_local_monday(topic):
    from plugins.operations.weekly_measurements import PlanReviews

    instant = datetime(2026, 1, 4, 17, 0, tzinfo=UTC)
    action = web.publish(topic)
    date_publication(topic, action, "2026-01-04")
    business = topic.scope["business_id"]
    peer = topic.workspace.create("西岸", business=business)
    west = topic.workspace.store(business, peer["topic_id"])
    version, policy = west.policy()
    policy["modules"]["research"] = True
    west.configure(dict(policy, timezone="America/Los_Angeles", enabled=True, topic="西岸",
                        goal="分析作品", account_id="me"), version)
    publish(west, key="west-article")
    with west.connection() as db:
        db.execute("UPDATE actions SET day='2025-12-28' WHERE id='west-article'")
    configure(topic, "2025-12-23", 0, dict(TARGET, name="西岸上周指标"))
    latest = configure(topic, "2025-12-29", 1, TARGET)
    plan = PlanReviews(business, topic.scope["run_epoch"], None, latest)
    for owner in (topic, west):
        policy = owner.policy()[1]
        with owner.connection() as db:
            plan.collect(owner, db, policy, local_day(policy, instant))
    groups = {g["topic_id"]: g for g in plan.history}
    assert groups[topic.scope["id"]]["week_end"] == "2026-01-04"
    assert groups[topic.scope["id"]]["metric"] == TARGET
    assert groups[west.scope["id"]]["week_end"] == "2025-12-28"
    assert groups[west.scope["id"]]["metric"]["name"] == "西岸上周指标"
    assert not plan.current


def test_different_release_of_the_same_manuscript_cannot_acknowledge_a_missing_measurement(topic):
    from plugins.operations.writing_drafts import DraftConflict

    action = web.publish(topic)
    date_publication(topic, action, sunday(topic))
    view = publication_measurements.catalog(topic, action)
    sample = reading(view)
    service.add_record(topic, "metric", dict(
        id="different-release", day=view["today"], value=0, account_id="me", content_id="approved",
        action_id="foreign", platform="xiaohongshu", name=sample["name"], unit="次",
        definition=sample["definition"], window_hours=24, source="已导入",
    ))
    assert not publication_measurements.catalog(topic, action)["items"]
    for call in (publication_measurements.check, publication_measurements.save):
        with pytest.raises(DraftConflict, match="其他发布记录"):
            call(topic, action, sample)
    assert len(topic.objects("metric")) == 1

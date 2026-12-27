"""A weekly metric is explicit, post-scoped, and never an approval to fetch or publish."""
from datetime import UTC, date, datetime, timedelta
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import operating_goals, service
from plugins.operations.policy import local_day
from tests.plugins import test_operations_plan_undo as support
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.test_operations_publication_measurements import reading
from tests.plugins.test_operations_topic_feedback import publish

topic = web.topic
plan = support.plan
TARGET = dict(name="有效咨询", definition="询问并按访客去重", unit="次", window_hours=24, weekday=1)
ROOT = "/api/plugins/operations"


def goal(store, revision=0, metric=TARGET):
    return dict(epoch=store.scope["run_epoch"], revision=revision, week="改善收纳方案",
                measure="周末另核对反馈", review_metric=metric)


def test_explicit_weekly_review_follows_the_original_post_and_invalidates_the_open_plan(topic):
    from hermes_cli import web_server

    action = web.publish(topic)
    scope = dict(business_id=topic.scope["business_id"], topic_id=topic.scope["id"])
    page = ROOT + "/operator"
    path = ROOT + "/content/publications/" + action + "/metrics"
    with TestClient(web_server.app) as client:
        assert client.post(page + "/objectives", params=scope, json=goal(topic)).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        unchanged = client.get(page, params=scope).json()
        assert not unchanged.get("measurement_reviews")
        saved = client.post(page + "/objectives", params=scope, json=goal(topic))
        assert saved.status_code == 200 and saved.json()["review_metric"] == TARGET
        before = client.get(page, params={**scope, "since": unchanged["snapshot_version"]}).json()
        group, = before["measurement_reviews"]
        assert group["due"] and group["topic_id"] == scope["topic_id"] and group["revision"] == 1
        assert (group["pending"], group["recorded"]) == (1, 0)
        row, = group["items"]
        assert row["action_id"] == action and row["state"] == "missing"
        assert "公开正文" not in str(group) and "account_id" not in str(group)
        since = {**scope, "since": before["snapshot_version"]}
        assert client.get(page, params=since).json() == {"unchanged": True}

        view = client.get(path, params=scope).json()
        assert view["review_metric"] == TARGET
        for hours in (48, 24):
            reply = client.post(path, params=scope, json=reading(view, window_hours=hours))
            assert reply.status_code == 200, reply.text
            fresh = client.get(page, params=since).json()
            current, = fresh["measurement_reviews"]
            assert current["pending"] == int(hours != 24)
            since["since"] = fresh["snapshot_version"]
        assert current["recorded"] == 1
        assert current["items"][0]["value"] == 0
        assert current["items"][0]["state"] == "recorded"
        assert client.get(page, params=since).json() == {"unchanged": True}
        assert not client.get(page, params={**scope, "day": view["today"]}).json().get("measurement_reviews")

        assert client.post(page + "/objectives", params=scope, json=goal(topic, 1, None)).status_code == 200
        assert not client.get(page, params=since).json().get("measurement_reviews")
        assert not client.get(path, params=scope).json().get("review_metric")
    assert len(topic.objects("metric")) == 2
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM operator_tasks").fetchone()


def test_metric_configuration_expires_with_the_week_and_rejects_bad_fields(topic):
    for bad in ([], {"weekday": 3}, {**TARGET, "name": " "}, {**TARGET, "unit": []},
                {**TARGET, "account_id": "not-user-input"}, {**TARGET, "weekday": True},
                {**TARGET, "weekday": 8}, {**TARGET, "window_hours": 0}, {**TARGET, "window_hours": 1.5}):
        with pytest.raises(ValueError):
            operating_goals.revise(topic, goal(topic, metric=bad))
    saved = operating_goals.revise(topic, goal(topic))
    assert saved["revision"] == 1 and saved["measure"] == "周末另核对反馈"
    assert operating_goals.context(topic, saved["day"])["review_metric"] == TARGET
    later = (date.fromisoformat(saved["day"]) + timedelta(days=7)).isoformat()
    assert "review_metric" not in operating_goals.context(topic, later)
    with pytest.raises(ValueError, match="已更新"):
        operating_goals.revise(topic, goal(topic, 0, None))

def test_open_review_matches_each_topic_and_hides_titles_on_logout(topic):
    from plugins.operations import login_status
    from plugins.operations.dashboard import operator_api
    from plugins.operations.workspaces import bind_scope

    def load_plan(since=""):
        with bind_scope(topic.scope["business_id"], topic.scope["id"]):
            return operator_api.overview(since=since)

    action = web.publish(topic)
    directory = topic.workspace
    scope = directory.create("另一个方向", business=topic.scope["business_id"])
    other = directory.store(scope["business_id"], scope["topic_id"])
    version, policy = other.policy()
    policy["modules"]["research"] = True
    other.configure(dict(policy, account_id="me", enabled=True, goal="收纳", topic="另一个方向"), version)
    publish(other, "other", account="me")
    publish(other, "wrong", account="elsewhere")
    publish(other, "unsure", state="unknown")
    publish(other, "debug", debug_id="test")
    operating_goals.revise(topic, goal(topic))
    first = load_plan()
    groups = {g["topic_id"]: g for g in first["measurement_reviews"]}
    assert set(groups) == {other.scope["id"], topic.scope["id"]}
    assert [item["action_id"] for item in groups[other.scope["id"]]["items"]] == ["other"]
    assert groups[topic.scope["id"]]["items"][0]["action_id"] == action
    assert load_plan(first["snapshot_version"])["unchanged"]
    login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state="logged_out"))
    closed = load_plan(first["snapshot_version"])
    assert len(closed["measurement_reviews"]) == 2
    assert all(g["unavailable"] and "items" not in g for g in closed["measurement_reviews"])
    assert not closed["active"] or not any(g.get("pending") for g in closed["measurement_reviews"])


def test_week_boundary_and_latest_sample_conflict_do_not_invent_a_result(topic):
    from plugins.operations import weekly_measurements
    from tests.plugins.test_operations_publication_measurements import date_publication

    action = web.publish(topic)
    date_publication(topic, action, "2025-12-29", "11:00")
    policy = topic.policy()[1]
    objective = dict(day="2025-12-29", revision=2, review_metric=dict(TARGET, weekday=3))

    def view(day):
        with topic.connection() as db:
            return weekly_measurements.review(topic, db, policy, day, objective)

    def sample(key, value, hour, **changes):
        data = dict(id=key, platform="xiaohongshu", account_id="me", content_id="approved", day="2025-12-29",
                    name=TARGET["name"], definition=TARGET["definition"], window_hours=24, unit="次",
                    source="导入", value=value, observed_at="2025-12-29T" + hour + ":00:00+08:00")
        service.add_record(topic, "metric", {**data, **changes})

    sample("wrong-account", 10, "16", account_id="someone")
    sample("wrong-note", 7, "15", publication_id="b" * 24)
    sample("wrong-basis", 2, "14", definition="另一口径")
    sample("internal", 8, "17", visibility="internal")
    sample("early", 2, "10")
    before = view("2025-12-30")
    assert before["review_on"] == "2025-12-31" and not before["due"]
    assert before["items"][0]["state"] == "missing"
    sample("missing-value", None, "12")
    assert view("2025-12-31")["items"][0]["state"] == "unknown"
    sample("first", 1, "13")
    sample("second", 2, "13")
    current = view("2026-01-01")
    assert current["due"] and current["pending"] == 1
    assert current["items"][0]["state"] == "conflict"
    assert "value" not in current["items"][0]
    sample("new", 0, "14")
    final = view("2026-01-04")
    assert final["pending"] == 0 and final["items"][0]["value"] == 0
    assert view("2026-01-05") is None
    assert not topic.objects("topic_feedback")


def test_weekly_focus_reaches_a_real_decision_turn_without_increasing_the_measurement_budget(topic, monkeypatch):
    from plugins.operations import operator_research
    from tests.plugins.operations_support import record_agent_requests
    from tests.plugins.test_operations_decision_agent import TOOLS

    web.publish(topic)
    policy = topic.policy()[1]
    day = local_day(policy)
    operating_goals.revise(topic, goal(topic))
    row = dict(id="focus", content_id="approved", account_id="me", platform="xiaohongshu", day=day,
               name=TARGET["name"], definition=TARGET["definition"], unit="次", value=0, window_hours=24,
               source="本地录入", publication_id=web.writes.NOTE)
    service.add_record(topic, "metric", row)
    for n in range(45):
        service.add_record(topic, "metric", {**row, "id": str(n), "publication_id": str(n),
                                              "content_id": "other-" + str(n), "window_hours": 12})
    requests = record_agent_requests(monkeypatch, lambda _: {}, expected_tools=TOOLS)
    operator_research.study(topic, policy, day)
    assert len(requests) == 1
    data = json.loads(requests[0][-1]["content"])
    assert data["objectives"]["review_metric"] == TARGET
    assert len(data["metrics"]) == 40 and data["metrics"][0]["id"] == "metric:focus"
    assert data["metrics"][0]["value"] == 0 and "publication_key" not in str(data["metrics"])
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1

def test_confirmed_task_keeps_its_pinned_metric_after_changing_the_goal(plan):
    from plugins.operations import operator_plan

    store, day, slots = plan
    version, policy = store.policy()
    operating_goals.revise(store, goal(store))
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots))
    task = support.cards(store)["topics"]
    assert task["objectives"]["review_metric"] == TARGET
    operator_plan.revise(store, task["id"], dict(action="edit", revision=task["revision"], instruction="已确认的安排"))
    before = support.cards(store)["topics"]
    updated = dict(TARGET, window_hours=48, weekday=3)
    operating_goals.revise(store, goal(store, 1, updated))
    list(operator_plan.scheduled(store, policy, datetime.now(UTC), slots))
    after = support.cards(store)["topics"]
    assert after["revision"] == before["revision"] and after["instruction"] == "已确认的安排"
    assert after["objectives"] == before["objectives"]
    assert operating_goals.context(store, day)["review_metric"] == updated
    store.plan_task_id = task["id"]
    assert operating_goals.context(store, day)["review_metric"] == TARGET
    assert store.policy() == (version, policy)


def test_full_operating_week_extends_beyond_the_recent_feedback_window(topic):
    from plugins.operations.dashboard import operator_api

    original = web.publish(topic)
    for index in range(16):
        publish(topic, f"extra-{index}", account="me")
    operating_goals.revise(topic, goal(topic))
    group, = operator_api.overview()["measurement_reviews"]
    assert group["pending"] == 17
    assert original in {item["action_id"] for item in group["items"]}
    assert len({item["action_id"] for item in group["items"]}) == 17

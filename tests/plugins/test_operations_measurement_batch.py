"""Atomic operator entry for a single topic and publication week's confirmed metric."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, operating_goals, publication_measurements
from plugins.operations.policy import local_day
from tests.plugins import test_operations_measurement_history as history
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.test_operations_publication_measurements import date_publication, reading
from tests.plugins.test_operations_topic_feedback import publish
from tests.plugins.test_operations_weekly_measurements import ROOT, TARGET, goal

topic = web.topic


@contextmanager
def api(store):
    from hermes_cli import web_server

    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = ROOT + "/operator"
    with TestClient(web_server.app) as client:
        assert client.post(path + "/weekly-measurements/preview", params=scope, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def overview(**extra):
            response = client.get(path, params={**scope, **extra})
            assert response.status_code == 200, response.text
            return response.json()

        def call(operation, body, status=200):
            response = client.post(path + "/weekly-measurements/" + operation, params=scope, json=body)
            assert response.status_code == status, response.text
            return response.json()

        yield overview, call


def group(store):
    action = web.publish(store)
    publish(store, "second")
    publish(store, "wrong", account="someone-else")
    publish(store, "unverified", state="unknown")
    operating_goals.revise(store, goal(store))
    return action


def request(view, actions):
    return dict(target_topic=view["topic_id"], week_start=view["week_start"], key=view["batch"]["key"],
                items=[dict(action_id=key, day=view["today"], time="", value=value) for key, value in actions])


def test_operator_previews_a_mixed_group_and_checks_transport_loss_without_another_write(topic):
    action = group(topic)
    with api(topic) as (plan, call):
        original = plan()
        current, = original["measurement_reviews"]
        assert current["batch"]["timezone"] == topic.policy()[1]["timezone"]
        assert {row["action_id"] for row in current["items"]} == {action, "second"}
        body = request(current, [(action, 0), ("second", 4)])
        preview = call("preview", body)
        assert [row["state"] for row in preview["items"]] == ["new", "new"]
        assert not topic.objects("metric")
        assert plan(since=original["snapshot_version"]) == {"unchanged": True}
        assert all(word not in json.dumps(preview, ensure_ascii=False)
                   for word in ("公开正文", "account_id", "note_id", "旧稿正文", "publication_key"))
        assert call("check", body)["state"] == "missing"
        committed = dict(body, review=preview["review"])
        result = call("save", committed)
        assert result["state"] == "saved" and result["saved"] == 2
        assert call("check", body)["state"] == "recorded"
        assert call("save", committed)["state"] == "recorded"
        updated, = plan(since=original["snapshot_version"])["measurement_reviews"]
        assert updated["pending"] == 0 and updated["recorded"] == 2
        assert {row["action_id"]: row["value"] for row in updated["items"]} == {action: 0, "second": 4}
        assert call("preview", body)["items"][0]["state"] == "recorded"
    samples = topic.objects("metric")
    assert len(samples) == 2 and {sample["action_id"] for sample in samples} == {action, "second"}
    assert all(sample["name"] == TARGET["name"] and sample["definition"] == TARGET["definition"]
               and sample["account_id"] == "me" and sample["window_hours"] == 24 for sample in samples)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM operator_tasks UNION ALL SELECT 1 FROM metric_review_due").fetchone()


def test_one_conflict_or_a_modified_confirmation_never_partially_records_a_batch(topic):
    action = group(topic)
    with api(topic) as (plan, call):
        current, = plan()["measurement_reviews"]
        body = request(current, [("second", 1), (action, 2)])
        preview = call("preview", body)
        committed = dict(body, review=preview["review"])
        call("save", body, 400)
        changed = dict(committed, items=[dict(body["items"][0], value=0), body["items"][1]])
        call("save", changed, 409)
        for bad in (dict(body["items"][0], account_id="other"), dict(body["items"][1], value=True),
                    dict(body["items"][0], value=None), dict(body["items"][0], time="30:00")):
            call("preview", dict(body, items=[bad]), 400)
        call("preview", dict(body, items=body["items"] * 2), 400)
        call("preview", dict(body, items=[]), 400)
        call("preview", dict(body, name="自行替换口径"), 400)
        call("preview", request(current, [("wrong", 2)]), 409)
        call("preview", request(current, [("unverified", 2)]), 409)
        assert not topic.objects("metric")
        first = publication_measurements.catalog(topic, action)
        publication_measurements.save(topic, action, reading(first, value=3))
        assert "第 2 篇" in call("save", committed, 409)["detail"]
        assert len(topic.objects("metric")) == 1
        amended = request(current, [("second", 1), (action, 3)])
        checked = call("preview", amended)
        assert [r["state"] for r in checked["items"]] == ["new", "recorded"]
        assert call("save", dict(amended, review=checked["review"]))["saved"] == 1
        assert len(topic.objects("metric")) == 2


def test_revising_the_goal_switching_topics_and_losing_the_login_invalidate_open_entries(topic):
    action = group(topic)
    other_scope = topic.workspace.create("同账号主题", business=topic.scope["business_id"])
    other = topic.workspace.store(other_scope["business_id"], other_scope["topic_id"])
    version, policy = other.policy()
    policy["modules"]["research"] = True
    other.configure(dict(policy, enabled=True, goal="记录数据", topic="同账号主题", account_id="me"), version)
    publish(other, "second")
    with api(topic) as (plan, call):
        groups = {r["topic_id"]: r for r in plan()["measurement_reviews"]}
        body = request(groups[topic.scope["id"]], [(action, 7), ("second", 1)])
        approved = dict(body, review=call("preview", body)["review"])
        call("save", dict(approved, target_topic=other_scope["topic_id"]), 409)
        other_body = request(groups[other_scope["topic_id"]], [("second", 0)])
        assert call("save", dict(other_body, review=call("preview", other_body)["review"]))["saved"] == 1
        assert not topic.objects("metric") and len(other.objects("metric")) == 1
        operating_goals.revise(topic, goal(topic, 1, dict(TARGET, name="预约")))
        call("save", approved, 409)
        active = next(r for r in plan()["measurement_reviews"] if r["topic_id"] == topic.scope["id"])
        fresh = request(active, [(action, 0)])
        consent = dict(fresh, review=call("preview", fresh)["review"])
        for state in ("logged_out", "logged_in"):
            login_status.observe(topic, dict(worker="web", platform="xiaohongshu", state=state,
                                             account_id="me" if state == "logged_in" else ""))
            call("save", consent, 409)
    assert not topic.objects("metric")


def test_previous_week_uses_its_last_goal_and_per_post_days_without_mutating_the_new_plan(topic):
    action = web.publish(topic)
    publish(topic, "another")
    last = history.sunday(topic)
    for key in (action, "another"):
        date_publication(topic, key, last)
    history.configure(topic, last, 0, TARGET)
    current = operating_goals.revise(topic, goal(topic, 1, dict(TARGET, name="本周订单")))
    with api(topic) as (plan, call):
        prior, = plan()["measurement_history"]
        assert "batch" not in plan(day=last)["measurement_history"][0]
        body = request(prior, [(action, 0), ("another", 6)])
        body["items"][1].update(day=last, time="19:00")
        premature = dict(body["items"][1], day=(date.fromisoformat(last) - timedelta(days=1)).isoformat())
        call("preview", dict(body, items=[premature]), 400)
        checked = call("preview", body)
        call("save", dict(body, review=checked["review"]))
        result = plan()
        assert result["objectives"] == current
        refreshed, = result["measurement_history"]
        assert refreshed["recorded"] == 2
        assert {row["observed_day"] for row in refreshed["items"]} == {last, local_day(topic.policy()[1])}
        assert all(row["name"] == TARGET["name"] for row in topic.objects("metric"))

def test_concurrent_saves_recover_a_single_batch_and_failure_on_the_second_row_rolls_back(topic):
    import sqlite3

    from plugins.operations import measurement_batch
    from plugins.operations.workspaces import Workspaces

    action = group(topic)
    with api(topic) as (plan, call):
        view, = plan()["measurement_reviews"]
        body = request(view, [(action, 5), ("second", 0)])
        consent = dict(body, review=call("preview", body)["review"])
    with topic.connection() as db:
        db.execute("""CREATE TRIGGER fail_second_review BEFORE DELETE ON metric_review_due
                     WHEN (SELECT count(*) FROM objects WHERE kind='metric')=2
                     BEGIN SELECT RAISE(ABORT,'interrupted second review'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted second"):
        measurement_batch.handle(topic, "save", consent)
    assert not topic.objects("metric")
    assert measurement_batch.handle(topic, "check", body)["missing"] == [action, "second"]
    with topic.connection() as db:
        db.execute("DROP TRIGGER fail_second_review")
        assert not db.execute("SELECT 1 FROM metric_review_due").fetchone()

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(measurement_batch.handle, topic, "save", consent) for _ in range(2)]
    assert sorted(job.result()["state"] for job in attempts) == ["recorded", "saved"]
    reopened = Workspaces().store()
    assert measurement_batch.handle(reopened, "check", body)["state"] == "recorded"
    assert len(reopened.objects("metric")) == 2


def test_shared_sampling_day_is_read_once_and_a_later_import_invalidates_the_preview(topic, monkeypatch):
    from plugins.operations import feedback

    action = group(topic)
    for index in range(17):
        publish(topic, f"post{index}")
    reads = []
    original = feedback.samples

    def samples(db, day, **kwargs):
        reads.append(day)
        return original(db, day, **kwargs)

    with api(topic) as (plan, call):
        view, = plan()["measurement_reviews"]
        assert len(view["items"]) == 19
        body = request(view, [(row["action_id"], 0) for row in view["items"]])
        with monkeypatch.context() as patch:
            patch.setattr(feedback, "samples", samples)
            preview = call("preview", body)
        assert reads == [view["today"]]
        posted = publication_measurements.catalog(topic, "second")
        publication_measurements.save(topic, "second", reading(posted, time="00:00", value=5))
        call("save", dict(body, review=preview["review"]), 409)
        assert len(topic.objects("metric")) == 1
        new = call("preview", body)
        assert {item["action_id"] for item in new["items"] if item["later_sample"]} == {"second"}
        assert call("save", dict(body, review=new["review"]))["saved"] == 19
        assert len(topic.objects("metric")) == 20
        updated, = plan()["measurement_reviews"]
        assert updated["pending"] == 0 and updated["recorded"] == 19
        latest = {row["action_id"]: row["value"] for row in updated["items"]}
        assert latest["second"] == 5 and latest[action] == 0

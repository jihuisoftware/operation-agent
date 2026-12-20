"""A due release exists even when no worker ever claims it."""
from datetime import UTC, datetime, timedelta
import json

from starlette.testclient import TestClient

from plugins.operations import content_release, publication_plan, service
from plugins.operations.execution.quality import report
from plugins.operations.policy import local_day
from plugins.operations.store import Store, encoded
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_content_review as support
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.test_operations_execution_quality import unknown
from tests.plugins.test_operations_publication_waiting import overdue

manuscript = support.manuscript
topic = writes.topic


def due(store, at):
    return report(store, local_day(store.policy()[1], at))["scheduled_publications"]


def test_offline_schedule_reconnect_and_success_have_one_denominator(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    at = datetime.fromisoformat(overdue(store, draft)["publish_at"])
    assert not publication_plan.publish_due(store, datetime.now(UTC))
    before = due(store, at)
    assert before["total"] == before["offline"] == before["not_admitted"] == 1
    assert before["admitted"] == 0 and before["admitted_ratio"] is None
    assert before["all_ratio"] == 0 and before["oldest"]["id"] == draft["id"]
    assert draft["title"] not in str(before)
    assert due(store, at)["offline"] == 1
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
    calls = support.desktop(store, monkeypatch)
    assert due(store, at)["waiting"] == 1
    assert publication_plan.publish_due(store, datetime.now(UTC))
    assert len(calls) == 1
    after = due(Workspaces().store(), at)
    assert after["total"] == after["admitted"] == after["confirmed"] == 1
    assert after["all_ratio"] == after["admitted_ratio"] == 1
    assert not after["oldest"] and not after["not_admitted"]


def test_actual_duplicate_hold_is_counted_without_promoting_an_unrelated_post(manuscript, monkeypatch):
    from tests.plugins.test_operations_duplicate_review import add_attempt
    store, _, day, draft = manuscript
    at = datetime.fromisoformat(overdue(store, draft)["publish_at"])
    add_attempt(store, draft, day)
    calls = support.desktop(store, monkeypatch)
    assert publication_plan.publish_due(store, datetime.now(UTC))
    counts = due(store, at)
    assert counts["safety"] == counts["blocked"] == counts["total"] == 1
    assert counts["admitted"] == counts["confirmed"] == 0 and not calls


def test_revoked_asset_is_a_safety_hold_even_if_the_schedule_is_later_cancelled(manuscript):
    from tests.plugins.test_operations_asset_consent import refresh, renew
    store, _, _, draft = manuscript
    release = overdue(store, draft)
    at = datetime.fromisoformat(release["publish_at"])
    renew(store)
    current = refresh(store)
    assert due(current, at)["safety"] == 1
    content_release.cancel(current, draft["id"], release["revision"])
    after = due(current, at)
    assert after["blocked"] == after["safety"] == 1 and after["admitted"] == 0


def test_delayed_topic_refresh_uses_original_withdrawal_time_after_reupload(manuscript, monkeypatch):
    from plugins.operations import workspace_resources
    from tests.plugins.test_operations_asset_consent import refresh, renew
    store, _, _, draft = manuscript
    at = datetime.fromisoformat(overdue(store, draft)["publish_at"])
    monkeypatch.setattr(workspace_resources, "now_iso", lambda: (at - timedelta(minutes=1)).isoformat())
    renew(store)
    current = refresh(store)
    assert due(current, at)["total"] == 0
    with current.connection() as db:
        assert content_release.load(db, draft["id"])["state"] == "needs_attention"


def test_release_revoked_before_deadline_is_not_a_future_miss(manuscript):
    from tests.plugins.test_operations_asset_consent import refresh, renew
    from plugins.operations.execution.publication_due import report as schedule
    from plugins.operations.attention import SOURCES
    store, policy, _, draft = manuscript
    at, _, _ = support.approve(store, draft)
    renew(store)
    current = refresh(store)
    with current.connection() as db:
        db.execute("PRAGMA query_only=ON")
        result = schedule(current, db, policy, local_day(policy, at), at + timedelta(seconds=5),
                          SOURCES["unverified"][1])
    assert result["total"] == 0


def test_phone_takeover_and_expired_online_signal_do_not_mutate_a_release(manuscript):
    from plugins.operations import phone_control
    from tests.plugins.test_operations_phone_control import request
    store, _, _, draft = manuscript
    at = datetime.fromisoformat(overdue(store, draft)["publish_at"])
    hold = request(store)
    assert phone_control.control(store.workspace, hold)["state"] == "held"
    counts = due(store, at)
    assert counts["takeover"] == counts["blocked"] == 1 and counts["offline"] == 0
    assert phone_control.control(store.workspace, {"action": "release", "id": hold["id"]})["state"] == "released"
    assert due(store, at)["offline"] == 1
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions").fetchone()


def test_cancel_after_deadline_survives_reapproval_but_future_cancellation_does_not(manuscript):
    store, _, _, draft = manuscript
    release = overdue(store, draft)
    at = datetime.fromisoformat(release["publish_at"])
    cancelled = content_release.cancel(store, draft["id"], release["revision"])
    next_release = content_release.review(store, draft["id"], {
        "version": 1, "expected_revision": cancelled["revision"], "content_revision": release["content_revision"]})
    assert datetime.fromisoformat(next_release["publish_at"]) > datetime.now(UTC)
    content_release.cancel(store, draft["id"], next_release["revision"])
    counts = due(Workspaces().store(), at)
    assert counts["total"] == counts["cancelled"] == counts["not_admitted"] == 1
    assert not counts["oldest"] and counts["admitted_ratio"] is None


def test_quota_move_and_safety_hold_do_not_disappear_or_borrow_a_later_action(manuscript):
    store, _, _, draft = manuscript
    value = overdue(store, draft)
    at = datetime.fromisoformat(value["publish_at"])
    with store.connection() as db:
        value.update(publish_at=(at + timedelta(microseconds=1)).isoformat())
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(value), "content-release:" + draft["id"]))
        value.update(publish_at=None, state="awaiting_verification", revision=value["revision"] + 1)
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(value), "content-release:" + draft["id"]))
    counts = due(store, at)
    assert counts["total"] == counts["not_admitted"] == 2
    assert counts["rescheduled"] == counts["safety"] == counts["blocked"] == 1


def test_cross_day_unclaimed_action_then_manual_confirmation_is_attributed_to_the_original_slot(topic):
    scheduled = datetime(2020, 1, 1, tzinfo=UTC)
    counts = due(topic, scheduled)
    assert counts["total"] == counts["admitted"] == counts["queued"] == 1
    assert counts["admitted_ratio"] == 0 and counts["all_ratio"] == 0
    assert not report(topic)["scheduled_publications"]["total"]
    command = unknown(topic)
    waiting = due(topic, scheduled)
    assert waiting["unknown"] == 1 and not waiting["confirmed"]
    identity = topic.command(command["id"])["action_id"]
    service.resolve_action(topic, identity, "published", "人工逐项核对")
    after = due(Workspaces().store(), scheduled)
    assert after["total"] == after["confirmed"] == 1 and after["admitted_ratio"] == 1
    assert after["unknown"] == 0 and "人工逐项核对" not in str(after)


def test_admitted_release_stays_with_its_original_day_after_edit_and_reapproval(topic):
    at = datetime(2020, 1, 1, tzinfo=UTC)
    command = unknown(topic)
    identity = topic.command(command["id"])["action_id"]
    with topic.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revision',2,'$.publish_at',?) "
                   "WHERE kind='content_release'", ("2020-01-02T04:00:00Z",))
    service.resolve_action(topic, identity, "published", "复核原稿")
    original = due(topic, at)
    new = due(topic, at + timedelta(days=1))
    assert original["confirmed"] == original["total"] == 1
    assert new["not_admitted"] == new["total"] == 1 and new["confirmed"] == 0


def test_http_waiting_is_scoped_and_does_not_echo_approved_payload(topic):
    from hermes_cli import web_server
    other = topic.workspace.create("另一主题", business=topic.scope["business_id"])
    query = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"], "day": "2020-01-01"}
    path = "/api/plugins/operations/execution-quality"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        value = client.get(path, params=query).json()["scheduled_publications"]
        assert value["queued"] == 1
        assert all(field not in json.dumps(value, ensure_ascii=False)
                   for field in ("account_id", "公开正文", "测试标题", "worker", "asset", "fixture"))
        query["topic_id"] = other["topic_id"]
        empty = client.get(path, params=query).json()["scheduled_publications"]
        assert empty["total"] == 0 and empty["all_ratio"] is None


def test_time_zone_day_and_rollback_of_replacement_are_read_only(tmp_path):
    store = Store(tmp_path / "test.db")
    original = {"content_id": "only", "state": "scheduled", "version": 0,
                "account_id": "private", "revision": 3, "publish_at": "2020-01-01T18:30:00Z"}
    store.put("content_release", original, "content-release:only")
    with store.connection() as db:
        db.execute("DELETE FROM objects WHERE id='content-release:only'")
        db.rollback()
    assert report(store, "2020-01-01")["scheduled_publications"]["total"] == 0
    counts = report(store, "2020-01-02")["scheduled_publications"]
    assert counts["total"] == counts["blocked"] == 1 and not counts["cancelled"]
    assert "private" not in str(counts)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id='content-release:only'",
                   (encoded({**original, "revision": 4, "publish_at": "2099-01-01T08:00:00Z"}),))
    moved = report(store, "2020-01-02")["scheduled_publications"]
    assert moved["total"] == moved["rescheduled"] == 1
    assert report(store, "2099-01-01")["scheduled_publications"]["total"] == 0

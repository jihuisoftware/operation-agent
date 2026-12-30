"""Only a matching account's receipts may inform the platform task check."""
import json

import pytest

from plugins.operations import web_activity, site_publications as sites
from tests.plugins import test_operations_site_publications as publication
from tests.plugins.test_operations_site_publications import POST, schedule, claim, permit, prepare, report
from tests.plugins.test_operations_scheduled_inboxes import observe
from tests.plugins.test_operations_site_lifecycle import editor_claim, inspect_request, lost_result

topic = publication.topic


def test_zhihu_round_trip_before_a_scheduled_post_requires_a_fresh_approval(topic):
    from datetime import UTC, datetime, timedelta
    from plugins.operations.store import Store

    observe(topic, "zhihu", "tea")
    due = datetime.now(UTC) + timedelta(minutes=5)
    schedule(topic, "zhihu", at=due.isoformat())
    observe(topic, "zhihu", "other")
    observe(topic, "zhihu", "tea")
    reopened = Store()
    sites.due(reopened, due)
    assert not claim(reopened)
    release, = sites.catalog(reopened, POST)["releases"]
    assert release["state"] == "blocked"


def test_zhihu_account_round_trip_invalidates_prepared_release_across_restart(topic):
    from plugins.operations.store import Store

    observe(topic, "zhihu", "tea")
    schedule(topic, "zhihu")
    cmd = claim(topic)
    prepare(topic, cmd)
    observe(topic, "zhihu", "other")
    observe(topic, "zhihu", "tea")
    with pytest.raises(ValueError):
        permit(Store(), cmd)
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits WHERE operation='site.publish'").fetchone()


def test_activity_distinguishes_editor_results_from_unknown_submission(topic):
    sites.change(topic, POST, inspect_request(topic))
    for code in ["occupied", "entry"]:
        cmd = editor_claim(topic)
        topic.acknowledge(cmd["id"], "web", {"state": "confirmed", "editor": code})
    lost_result(topic)
    result = web_activity.recent(topic)
    assert [(r["intent"], r["state"]) for r in result["runs"]] == [
        ("site.publish", "unknown"), ("site.editor.inspect", "entry"), ("site.editor.inspect", "blocked")
    ]
    assert result["runs"][-1]["editor"] == "occupied"
    assert "春茶" not in json.dumps(result, ensure_ascii=False)


def test_site_check_is_read_only_and_cannot_lend_verified_posts_across_logins(topic):
    from plugins.operations import platform_checks

    schedule(topic, "douyin")
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    topic.acknowledge(cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"])

    def page():
        data = platform_checks.report(topic)
        assert len(data["platforms"]) == 7
        assert all(text not in json.dumps(data, ensure_ascii=False)
                   for text in ("春茶", "先温杯", "https://", "p100", cmd["id"]))
        return next(p for p in data["platforms"] if p["site"] == "douyin")

    first = page()
    assert first["distribution"] and first["verified_account"]
    assert [(r["intent"],r["state"]) for r in first["receipts"]] == [("site.publish", "confirmed")]
    observe(topic, "douyin")
    assert page() == first
    observe(topic, "douyin", "other")
    assert not page()["receipts"]
    observe(topic, "douyin")
    assert not page()["receipts"]
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 2

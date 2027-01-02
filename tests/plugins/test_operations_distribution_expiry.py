"""A distribution timeout never creates a new send or extends a recovery authorization."""
from datetime import UTC, datetime, timedelta
import time
from unittest.mock import patch

import pytest

from plugins.operations import readiness, site_history, site_publications as sites
from plugins.operations.store import Store
from tests.plugins import test_operations_site_publications as distribution
from tests.plugins.test_operations_site_lifecycle import lost_result, publish, release
from tests.plugins.test_operations_site_publications import POST, claim, permit, prepare, report, schedule

topic = distribution.topic


def timeout(store, *, elapsed=5):
    with store.connection() as db:
        cmd, = db.execute("SELECT id FROM commands WHERE kind='site_publish' AND state IN ('queued','running')").fetchall()
        db.execute("UPDATE commands SET expires=? WHERE id=?", (time.time() - elapsed, cmd["id"]))
    return cmd["id"]


def act(store, row, action="check"):
    return sites.change(store, POST, dict(action=action, release=row["id"], revision=row["revision"]))


def no_repeat(store, submissions):
    with store.connection() as db:
        assert db.execute("""SELECT count(*) FROM commands WHERE kind='site_publish'
                           AND json_extract(payload,'$.verify_only')=0""").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits WHERE operation='site.publish'").fetchone()[0] == submissions
        assert db.execute("SELECT sum(amount) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1


def test_only_an_expired_unclaimed_upload_can_be_closed_without_a_worker(topic):
    schedule(topic, "douyin")
    old = timeout(topic)
    item = release(topic)
    assert item["state"] == "blocked"
    with pytest.raises(ValueError):
        act(topic, item)
    act(topic, item, "cancel")
    assert release(topic)["state"] == "cancelled"
    assert topic.command(old)["state"] == "cancelled"
    assert not claim(topic)
    no_repeat(topic, 0)


@pytest.mark.parametrize("step", ["claimed", "prepared", "submitted"])
def test_expired_claim_matches_worker_sweep_and_only_a_read_can_replace_it(topic, step):
    schedule(topic, "douyin", auto_check=True)
    cmd = claim(topic)
    if step != "claimed":
        prepare(topic, cmd)
    if step == "submitted":
        permit(topic, cmd)
    timeout(topic)
    current = release(topic)
    assert current["state"] == "unknown"
    history, = site_history.listing(topic, status="attention")["items"]
    assert history == current and "等待桌面" not in current["detail"]
    with pytest.raises(ValueError):
        act(topic, current, "cancel")
    with pytest.raises(ValueError):
        schedule(topic, "douyin")
    act(topic, current)
    with pytest.raises(ValueError):
        act(topic, current)
    with topic.connection() as db:
        assert db.execute("SELECT state FROM commands WHERE id=?", (cmd["id"],)).fetchone()[0] == "unknown"
        assert not db.execute("SELECT 1 FROM directory.account_leases WHERE command_id=?", (cmd["id"],)).fetchone()
        assert not db.execute("SELECT 1 FROM directory.principal_leases WHERE command_id=?", (cmd["id"],)).fetchone()
    check = claim(topic)
    assert check["intent"] == "site.publication.verify" and not check.get("write_attempt")
    with pytest.raises(ValueError):
        permit(topic, check)
    topic.acknowledge(check["id"], "web", report(check))
    assert release(topic)["state"] == "published"
    assert not sites.due(Store(), datetime.now(UTC) + timedelta(minutes=2))
    assert not claim(topic)
    no_repeat(topic, int(step == "submitted"))


def test_takeover_before_optional_read_is_queued_invalidates_the_one_shot_permission(topic):
    row = lost_result(topic, auto_check=True)
    when = datetime.fromisoformat(row["reconcile_at"])
    readiness.takeover(topic, "desk", True)
    readiness.takeover(topic, "desk", False)
    sites.due(Store(), when)
    assert not claim(topic)
    current = release(topic)
    assert current["state"] == "unknown" and not current.get("reconcile_at")
    act(topic, current)
    check = claim(topic)
    assert check["intent"] == "site.publication.verify" and not check.get("write_attempt")
    topic.acknowledge(check["id"], "web", report(check))
    assert release(topic)["state"] == "published"
    no_repeat(topic, 1)


def test_a_late_sweep_cannot_start_a_new_automatic_window_the_next_day(topic):
    schedule(topic, "douyin", auto_check=True)
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    timeout(topic, elapsed=86400)
    assert topic.command(cmd["id"])["state"] == "unknown"
    current = release(Store())
    assert not current.get("reconcile_at") and current["state"] == "unknown"
    assert not sites.due(topic, datetime.now(UTC) + timedelta(minutes=3))
    assert not claim(topic)
    no_repeat(topic, 1)


def test_manual_refresh_after_expired_background_read_advances_the_sampling_window_once(topic):
    first = publish(topic)
    assert sites.due(topic, first)
    expired = claim(topic)
    assert expired["payload"]["sampling"] == 1
    timeout(topic)
    current = release(topic)
    assert current["state"] == "published" and current["counts"]["views"] == 25
    act(topic, current)
    check = claim(topic)
    assert not check["payload"].get("sampling") and not check.get("write_attempt")
    updated = report(check)
    updated["post"]["counts"]["views"] = 32
    topic.acknowledge(check["id"], "web", updated)
    row = release(topic)
    assert row["counts"]["views"] == 32
    assert datetime.fromisoformat(row["next_check"]) == first + timedelta(hours=23)
    assert not sites.due(topic, first + timedelta(seconds=30))
    assert not claim(topic)
    no_repeat(topic, 1)


@pytest.mark.parametrize("mode", ["recovery", "sampling"])
def test_expired_read_window_is_checked_again_at_the_page_and_on_receipt(topic, mode):
    if mode == "recovery":
        when = datetime.fromisoformat(lost_result(topic, auto_check=True)["reconcile_at"])
    else:
        when = publish(topic)
    assert sites.due(topic, when + timedelta(minutes=29, seconds=59))
    cmd = claim(topic)
    assert cmd["intent"] == "site.publication.verify"
    changed = report(cmd)
    changed["post"]["counts"]["views"] = 951
    with patch.object(sites, "datetime") as clock:
        clock.now.return_value = when + timedelta(minutes=30, seconds=1)
        with pytest.raises(ValueError):
            sites.check(topic, dict(id=cmd["id"], worker="web"))
        topic.acknowledge(cmd["id"], "web", changed)
    latest = release(topic)
    assert latest["state"] == ("unknown" if mode == "recovery" else "published")
    assert not latest.get("reconcile_at")
    assert not any(m["value"] == 951 for m in topic.objects("metric"))
    if mode == "sampling":
        assert latest["counts"]["views"] == 25
    act(topic, latest)
    check = claim(topic)
    assert check["intent"] == "site.publication.verify" and not check.get("write_attempt")
    assert not check["payload"].get("sampling") and not check["payload"].get("reconcile")
    no_repeat(topic, 1)


def test_closing_unclaimed_task_does_not_cancel_a_sibling_or_reuse_the_original_approval(topic):
    schedule(topic, "douyin", "bilibili")
    entries = sites.catalog(topic, POST)["releases"]
    first = next(r for r in entries if r["site"] == "douyin")
    with topic.connection() as db:
        db.execute("UPDATE commands SET expires=0 WHERE json_extract(payload,'$.site_release')=?", (first["id"],))
    expired, = site_history.listing(topic, status="attention")["items"]
    assert expired["timeout"] == "pickup"
    act(topic, expired, "cancel")
    with pytest.raises(ValueError):
        act(topic, expired, "cancel")
    cmd = claim(topic)
    assert cmd["payload"]["platform"] == "bilibili"
    prepare(topic, cmd)
    permit(topic, cmd)
    topic.acknowledge(cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"])
    states = {i["site"]: i["state"] for i in sites.catalog(topic, POST)["releases"]}
    assert states == {"bilibili": "published", "douyin": "cancelled"}
    assert not claim(topic)

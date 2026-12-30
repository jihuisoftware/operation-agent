"""A distribution must survive a slow sibling and respect withdrawal at every read boundary."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from plugins.operations import (
    site_publications as sites,
    site_publication_receipts as receipts,
)
from plugins.operations.store import Store
from tests.plugins import test_operations_site_publications as publication
from tests.plugins.test_operations_site_publications import (
    POST,
    claim,
    permit,
    prepare,
    report,
    schedule,
)

topic = publication.topic


def release(store):
    (row,) = sites.catalog(store, POST)["releases"]
    return row


def publish(store):
    schedule(store, "douyin", track=True)
    cmd = claim(store)
    prepare(store, cmd)
    permit(store, cmd)
    store.acknowledge(cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"])
    return datetime.fromisoformat(release(store)["next_check"])


def stop(store):
    row = release(store)
    sites.change(
        store,
        POST,
        {"action": "stop_tracking", "release": row["id"], "revision": row["revision"]},
    )


def test_stop_while_first_check_is_queued_keeps_prior_counts(topic):
    first = publish(topic)
    assert sites.due(topic, first)
    stop(Store())
    assert claim(topic) is None
    assert release(topic)["state"] == "published"
    assert not sites.due(topic, first + timedelta(hours=23))


@pytest.mark.parametrize("last", [False, True])
def test_stop_during_read_withholds_late_count_and_does_not_cancel_publication(
    topic, last
):
    first = publish(topic)
    when = first + timedelta(hours=23 if last else 0)
    if last:
        assert sites.due(topic, when)
    assert sites.due(topic, when)
    cmd = claim(topic)
    assert cmd["intent"] == "site.publication.verify"
    body = {"id": cmd["id"], "worker": "web"}
    assert sites.check(topic, body)["ok"]
    stop(Store())
    from tests.plugins.test_operations_write_attempts import poll

    assert poll(topic, site_publish_protocol=1, web_protocol=1)["cancel_commands"] == [
        cmd["id"]
    ]
    with pytest.raises(ValueError):
        sites.check(topic, body)
    result = report(cmd)
    result["post"]["counts"] = {"likes": 100}
    with patch.object(receipts, "now_iso", return_value=when.isoformat()):
        topic.acknowledge(cmd["id"], "web", result)
    saved = release(topic)
    assert saved["state"] == "published" and saved["counts"]["likes"] == 2
    assert not any(m["value"] == 100 for m in topic.objects("metric"))
    assert not saved.get("next_check")
    assert not claim(topic)


def test_relogin_during_sampling_drops_the_previous_accounts_result(topic):
    from tests.plugins.test_operations_scheduled_inboxes import observe

    first = publish(topic)
    assert sites.due(topic, first)
    cmd = claim(topic)
    observe(topic, "douyin", "someone-else")
    observe(topic, "douyin")
    result = report(cmd)
    result["post"]["counts"] = {"views": 999}
    topic.acknowledge(cmd["id"], "web", result)
    assert release(topic)["counts"]["views"] == 25
    assert not any(m["value"] == 999 for m in topic.objects("metric"))


def test_other_sites_can_still_start_after_a_slow_first_upload(topic, monkeypatch):
    import time

    schedule(topic, "douyin", "bilibili", "weibo")
    first = claim(topic)
    prepare(topic, first)
    future = time.time() + 180
    monkeypatch.setattr(time, "time", lambda: future)
    topic.acknowledge(
        first["id"],
        "web",
        {"state": "failed", "submitted": False},
        write_attempt=first["write_attempt"],
    )
    second = claim(topic)
    assert second and second["payload"]["platform"] != first["payload"]["platform"]
    assert second["intent"] == "site.publish"
    assert not claim(topic)


def lost_result(store, **options):
    schedule(store, "douyin", **options)
    cmd = claim(store)
    prepare(store, cmd)
    permit(store, cmd)
    store.acknowledge(
        cmd["id"],
        "web",
        {"state": "unknown", "submitted": True},
        write_attempt=cmd["write_attempt"],
    )
    return release(store)


@pytest.mark.parametrize("success", [True, False])
def test_authorized_recheck_runs_once_after_restart_and_cannot_submit(topic, success):
    row = lost_result(topic, auto_check=True)
    when = datetime.fromisoformat(row["reconcile_at"])
    assert not sites.due(topic, when - timedelta(seconds=1))
    assert sites.due(Store(), when)
    probe = claim(topic)
    assert probe["intent"] == "site.publication.verify" and not probe.get(
        "write_attempt"
    )
    assert not probe["payload"].get("url")
    with pytest.raises(ValueError):
        permit(topic, probe)
    topic.acknowledge(
        probe["id"], "web", report(probe) if success else {"state": "unknown"}
    )
    final = release(topic)
    assert final["state"] == ("published" if success else "unknown")
    assert not final.get("reconcile_at")
    assert not sites.due(Store(), when + timedelta(minutes=5))
    assert not claim(topic)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 2
        assert (
            db.execute(
                "SELECT count(*) FROM directory.charges WHERE kind='publish'"
            ).fetchone()[0]
            == 1
        )


@pytest.mark.parametrize("change", ["stop", "account", "plan"])
def test_recheck_is_scoped_to_this_account_and_plan(topic, change):
    row = lost_result(topic, auto_check=True)
    when = datetime.fromisoformat(row["reconcile_at"])
    if change == "stop":
        sites.change(
            topic,
            POST,
            dict(action="stop_recheck", release=row["id"], revision=row["revision"]),
        )
    elif change == "account":
        from tests.plugins.test_operations_scheduled_inboxes import observe

        observe(topic, "douyin", "changed")
        observe(topic, "douyin")
    else:
        v, p = topic.policy()
        topic.configure({**p, "goal": "新的运营目标"}, v)
    sites.due(Store(), when)
    assert not claim(topic)
    assert not release(topic).get("reconcile_at")
    assert release(topic)["state"] == "unknown"


def test_cross_site_history_groups_tasks_and_never_exposes_publication_credentials(
    topic,
):
    from plugins.operations.dashboard.content_api import distributions

    schedule(topic, "douyin", "weibo")
    first = claim(topic)
    prepare(topic, first)
    permit(topic, first)
    topic.acknowledge(
        first["id"],
        "web",
        {"state": "unknown", "submitted": True},
        write_attempt=first["write_attempt"],
    )
    history = distributions(status="attention")
    assert history["counts"]["pending"] == 1 and history["counts"]["attention"] == 1
    (record,) = history["items"]
    assert (
        record["site"] == first["payload"]["platform"] and record["content_id"] == POST
    )
    assert not (
        {"review", "binding", "body", "media", "command", "attempt", "target"}
        & set(record)
    )
    assert distributions(site=record["site"], status="pending")["total"] == 0
    other = topic.workspace.create("同业务新主题", business=topic.scope["business_id"])
    from plugins.operations.site_history import listing

    assert (
        listing(topic.workspace.store(other["business_id"], other["topic_id"]))["total"]
        == 0
    )


def inspect_request(store):
    catalog = sites.catalog(store, POST)
    chosen = {
        o["site"]: o["binding"]
        for o in catalog["options"]
        if o["site"] in ("douyin", "weibo")
    }
    return dict(
        action="inspect", review=catalog["review"], targets=chosen, video_mode=False
    )


def editor_claim(store):
    from tests.plugins.test_operations_write_attempts import poll

    return poll(store, site_publish_protocol=1, site_editor_protocol=1, web_protocol=1)[
        "command"
    ]


def test_editor_probe_is_content_free_meter_free_and_cannot_authorize_publication(
    topic,
):
    request = inspect_request(topic)
    pending = sites.change(topic, POST, request)
    assert len(pending["inspections"]) == 2
    assert not claim(topic)
    assert not pending["releases"]
    sites.change(topic, POST, request)
    for _ in range(2):
        cmd = editor_claim(topic)
        assert cmd["intent"] == "site.editor.inspect" and not cmd.get("write_attempt")
        assert cmd["payload"]["shape"] == {
            "title": 2,
            "body": 9,
            "media": 1,
            "video": False,
            "formats": ["png"],
        }
        assert not ({"title", "body", "files", "media", "video"} & set(cmd["payload"]))
        with pytest.raises(ValueError):
            permit(topic, cmd)
        topic.acknowledge(
            cmd["id"],
            "web",
            {"state": "confirmed", "editor": "ready", "body": "不可保留的网页文字"},
        )
        assert "body" not in topic.command(cmd["id"])["result"]
    assert not editor_claim(topic)
    assert {entry["state"] for entry in sites.catalog(topic, POST)["inspections"]} == {
        "ready"
    }
    with topic.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM directory.charges WHERE kind='publish'"
        ).fetchone()
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_editor_probe_stale_editor_or_changed_account_cannot_be_shown_as_ready(topic):
    from tests.plugins.test_operations_scheduled_inboxes import observe

    sites.change(topic, POST, inspect_request(topic))
    cmd = editor_claim(topic)
    observe(topic, cmd["payload"]["platform"], "replaced")
    topic.acknowledge(cmd["id"], "web", {"state": "confirmed", "editor": "ready"})
    assert topic.command(cmd["id"])["result"]["state"] != "confirmed"
    assert not any(
        entry["state"] == "ready" for entry in sites.catalog(topic, POST)["inspections"]
    )


def test_cancelled_recovery_is_not_automatically_reissued_after_manual_takeover(topic):
    from plugins.operations.readiness import takeover

    row = lost_result(topic, auto_check=True)
    when = datetime.fromisoformat(row["reconcile_at"])
    assert sites.due(topic, when)
    assert takeover(topic, "desk", True)["held"]
    takeover(topic, "desk", False)
    assert not sites.due(Store(), when + timedelta(minutes=1))
    assert not claim(topic)
    assert not release(topic).get("reconcile_at")

"""Real schedules, account claims and one-use upload and publication permits."""

import base64
from datetime import datetime, timedelta, UTC
import json

import pytest

from plugins.operations import business_run, runtime, site_publications as sites
from plugins.operations.store import Store
from tests.plugins.test_operations_scheduled_inboxes import observe, setup_sites
from tests.plugins.test_operations_write_attempts import poll

COVER = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
POST = "sample"


@pytest.fixture
def topic(tmp_path, monkeypatch):
    store, _ = setup_sites(tmp_path, monkeypatch)
    version, policy = store.policy()
    policy["modules"].update(dm=False, publish=False, content=True)
    policy["web_distribution"] = True
    policy["limits"]["publish"] = 6
    store.configure(policy, version)
    with store.workspace.connection() as db:
        db.execute(
            "UPDATE preferences SET data=json_set(data,'$.publish',6) WHERE id='limits'"
        )
    image = store.add_asset("茶.png", base64.b64decode(COVER), True)
    store.put(
        "content",
        {
            "title": "春茶",
            "body": "先温杯。\n再泡茶。",
            "source_ids": [],
            "asset_ids": [image],
            "authorship": {"kind": "human_original", "declared": True},
        },
        POST,
    )
    return store


def schedule(store, *platforms, **changes):
    options = sites.catalog(store, POST)
    selected = {
        o["site"]: o["binding"] for o in options["options"] if o["site"] in platforms
    }
    assert selected.keys() == set(platforms)
    body = dict(
        action="approve",
        review=options["review"],
        targets=selected,
        confirmed=True,
        **changes,
    )
    return sites.change(store, POST, body)


def claim(store):
    return poll(store, site_publish_protocol=1, web_protocol=1)["command"]


def permit(store, cmd, step=None):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return business_run.permit_submit(
            store,
            db,
            cmd["id"],
            "web",
            store.scope["run_epoch"],
            write_attempt=cmd.get("write_attempt"),
            step=step,
        )


def prepare(store, cmd):
    return sites.prepare(
        store, {"id": cmd["id"], "worker": "web", "write_attempt": cmd["write_attempt"]}
    )


def report(cmd):
    p = cmd["payload"]
    return {
        "state": "confirmed",
        "post": {
            "id": "p100",
            "url": p["origin"] + "/article/p100",
            "account": p["account_id"],
            "title": "春茶",
            "body": "先温杯。\n再泡茶。",
            "media": p["media"],
            "counts": {"views": 25, "likes": 2},
        },
    }


def test_two_sites_separate_claims_and_verified_metrics(topic):
    schedule(topic, "douyin", "bilibili")
    assert not poll(topic, site_reply_protocol=1, web_protocol=1)["command"]
    assert not topic.claim("legacy", web_protocol=1)
    for _ in range(2):
        cmd = claim(topic)
        assert cmd["intent"] == "site.publish"
        with pytest.raises(ValueError):
            permit(topic, cmd)
        assert prepare(topic, cmd)["files"][0]["data"] == COVER
        with pytest.raises(ValueError):
            prepare(topic, cmd)
        assert permit(topic, cmd)["operation"] == "site.publish"
        with pytest.raises(ValueError):
            permit(topic, cmd)
        topic.acknowledge(
            cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"]
        )
    rows = sites.catalog(Store(), POST)["releases"]
    assert {r["site"] for r in rows if r["state"] == "published"} == {
        "douyin",
        "bilibili",
    }
    assert all(r["counts"] == {"views": 25, "likes": 2} for r in rows)
    with pytest.raises(ValueError):
        schedule(topic, "douyin")
    with topic.connection() as db:
        assert (
            db.execute(
                "SELECT sum(amount) FROM directory.charges WHERE kind='publish'"
            ).fetchone()[0]
            == 2
        )


def test_deferred_publication_survives_restart_and_has_no_automatic_replay(topic):
    due = datetime.now(UTC) + timedelta(minutes=30)
    schedule(topic, "douyin", at=due.isoformat())
    assert not claim(topic)
    runtime.tick(Store(), due, scheduled=True)
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    mismatch = report(cmd)
    mismatch["post"]["body"] = "另一篇文章"
    topic.acknowledge(cmd["id"], "web", mismatch, write_attempt=cmd["write_attempt"])
    (row,) = sites.catalog(topic, POST)["releases"]
    assert row["state"] == "unknown"
    runtime.tick(Store(), due + timedelta(minutes=1), scheduled=True)
    assert not claim(topic)
    sites.change(
        topic, POST, dict(action="check", release=row["id"], revision=row["revision"])
    )
    check = claim(topic)
    assert check["intent"] == "site.publication.verify" and not check.get(
        "write_attempt"
    )
    with pytest.raises(ValueError):
        permit(topic, check)
    topic.acknowledge(check["id"], "web", report(check))
    assert sites.catalog(topic, POST)["releases"][0]["state"] == "published"


@pytest.mark.parametrize("change", ["switch", "edit", "revoke", "cancel"])
def test_invalidation_after_upload_fences_final_click(topic, change):
    schedule(topic, "douyin")
    cmd = claim(topic)
    prepare(topic, cmd)
    if change == "switch":
        observe(topic, "douyin", "other")
        observe(topic, "douyin")
    elif change == "edit":
        with topic.connection() as db:
            db.execute(
                "UPDATE objects SET data=json_set(data,'$.body','不同内容') WHERE id=?",
                (POST,),
            )
    elif change == "revoke":
        from plugins.operations.service import revoke_asset

        revoke_asset(topic, cmd["payload"]["media"][0])
    else:
        (row,) = sites.catalog(topic, POST)["releases"]
        sites.change(
            topic,
            POST,
            dict(action="cancel", release=row["id"], revision=row["revision"]),
        )
    with pytest.raises(ValueError):
        permit(topic, cmd)
    with topic.connection() as db:
        assert not db.execute(
            "SELECT 1 FROM write_permits WHERE operation='site.publish'"
        ).fetchone()


def test_preview_cannot_expand_scope_or_use_unapproved_video(topic):
    page = sites.catalog(topic, POST)
    data = dict(
        review=page["review"],
        action="approve",
        confirmed=True,
        targets={"weibo": page["options"][0]["binding"]},
    )
    with pytest.raises(ValueError):
        sites.change(topic, POST, data)
    with pytest.raises(ValueError):
        schedule(
            topic,
            "douyin",
            video={"data": COVER, "name": "fake.mp4", "authorized": True},
        )
    version, policy = topic.policy()
    policy["limits"]["publish"] = 1
    topic.configure(policy, version)
    with pytest.raises(ValueError):
        schedule(topic, "weibo", "douyin")
    assert not claim(topic)


def test_opted_in_sampling_uses_only_verified_address_and_never_reposts(topic):
    from plugins.operations import site_publication_receipts as receipts
    from unittest.mock import patch

    schedule(topic, "douyin", track=True)
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    topic.acknowledge(cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"])
    (initial,) = sites.catalog(topic, POST)["releases"]
    next_at = datetime.fromisoformat(initial["next_check"])
    assert not sites.due(topic, next_at - timedelta(seconds=1))
    assert sites.due(Store(), next_at)
    probe = claim(topic)
    assert probe["intent"] == "site.publication.verify"
    assert probe["payload"]["url"] == initial["url"]
    result = report(probe)
    result["post"]["counts"] = {"views": 36}
    with patch.object(receipts, "now_iso", return_value=next_at.isoformat()):
        topic.acknowledge(probe["id"], "web", result)
    (row,) = sites.catalog(topic, POST)["releases"]
    assert row["counts"] == {"views": 36}
    (sample,) = [m for m in topic.objects("metric") if m["window_hours"] == 1]
    assert sample["value"] == 36
    sites.change(
        topic,
        POST,
        dict(action="stop_tracking", release=row["id"], revision=row["revision"]),
    )
    assert not sites.due(topic, next_at + timedelta(hours=23))
    with topic.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM write_permits").fetchone()[0] == 2


def test_without_consent_no_background_navigation_and_wrong_origin_cannot_close(topic):
    schedule(topic, "douyin")
    cmd = claim(topic)
    prepare(topic, cmd)
    permit(topic, cmd)
    result = report(cmd)
    result["post"]["url"] = "https://attacker.example/article/p100"
    topic.acknowledge(cmd["id"], "web", result, write_attempt=cmd["write_attempt"])
    (row,) = sites.catalog(topic, POST)["releases"]
    assert row["state"] == "unknown" and not row.get("next_check")
    assert not sites.due(topic, datetime.now(UTC) + timedelta(hours=2))
    assert not topic.objects("metric")


def test_revoking_distribution_cancels_future_slots_and_discards_the_clip(topic):
    import hashlib

    def box(kind, contents):
        return (len(contents) + 8).to_bytes(4, "big") + kind + contents

    movie = (
        box(b"ftyp", b"isom")
        + box(b"moov", box(b"trak", box(b"mdia", box(b"hdlr", bytes(8) + b"vide"))))
        + box(b"mdat", b"sample")
    )
    video = {
        "authorized": True,
        "name": "tea.mp4",
        "sha256": hashlib.sha256(movie).hexdigest(),
        "data": base64.b64encode(movie).decode(),
    }
    schedule(
        topic,
        "weibo",
        video=video,
        at=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )
    version, policy = topic.policy()
    topic.configure({**policy, "web_distribution": False}, version)
    with topic.connection() as db:
        assert db.execute("SELECT 1 FROM site_clips").fetchone() is None
    (row,) = sites.catalog(topic, POST)["releases"]
    assert row["state"] == "cancelled"


def test_a_cancelled_approval_cannot_be_replayed_by_an_old_window(topic):
    preview = sites.catalog(topic, POST)
    destination = next(
        option for option in preview["options"] if option["site"] == "douyin"
    )
    request = dict(
        action="approve",
        review=preview["review"],
        confirmed=True,
        targets={"douyin": destination["binding"]},
    )
    (queued,) = sites.change(topic, POST, request)["releases"]
    sites.change(
        topic,
        POST,
        dict(action="cancel", release=queued["id"], revision=queued["revision"]),
    )
    with pytest.raises(ValueError):
        sites.change(topic, POST, request)
    assert claim(topic) is None
    schedule(topic, "douyin")
    assert claim(topic)["intent"] == "site.publish"


def test_unverified_post_without_a_submit_permit_cannot_be_counted(topic):
    schedule(topic, "weibo")
    cmd = claim(topic)
    prepare(topic, cmd)
    topic.acknowledge(cmd["id"], "web", report(cmd), write_attempt=cmd["write_attempt"])
    (row,) = sites.catalog(topic, POST)["releases"]
    assert row["state"] != "published"
    assert not topic.objects("metric")


def test_next_claim_receives_a_scoped_distribution_reminder_not_an_action_review(topic):
    schedule(topic, "douyin", "bilibili")
    first = claim(topic)
    prepare(topic, first)
    permit(topic, first)
    topic.acknowledge(first["id"], "web", report(first), write_attempt=first["write_attempt"])
    topic.event("publication_notice", {"site": "older", "content_id": POST, "state": "published"})
    topic.event("publication_notice", {"action_id": "review", "platform": "published"})
    response = poll(topic, site_publish_protocol=1, web_protocol=1, notify=True)
    assert response["command"]["payload"]["platform"] != first["payload"]["platform"]
    assert [n["action_id"] for n in response["publication_notices"]] == ["review"]
    reminder, = [n for n in response["operator_notices"] if n.get("destination") == "distribution"]
    assert reminder["scope"]["topic_id"] == topic.scope["id"]
    assert "已核实发布" in reminder["message"]
    assert not poll(topic, notify=True, notice_ack=[reminder["id"]])["operator_notices"]
    assert not poll(topic, "other", notify=True)["operator_notices"]

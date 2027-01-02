"""A lost response to a multi-site approval can be checked without submitting anything again."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import hashlib
import json
import sqlite3
from threading import Barrier

from fastapi import Depends, FastAPI
import pytest
from starlette.testclient import TestClient

from plugins.operations import site_publications as sites
from plugins.operations.dashboard import content_api, workspace_api
from tests.plugins import test_operations_site_publications as distribution

topic = distribution.topic
POST = distribution.POST
PATH = "/content/" + POST + "/distribution"


@pytest.fixture
def client(topic):
    app = FastAPI()
    app.include_router(content_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as session:
        yield session


def approval(store, *destinations, token="a", **fields):
    options = sites.catalog(store, POST)
    targets = {o["site"]: o["binding"] for o in options["options"] if o["site"] in destinations}
    assert set(targets) == set(destinations)
    return dict(action="approve", approval_id=token * 32, confirmed=True,
                review=options["review"], targets=targets, **fields)


def probe(body):
    return dict(approval_id=body["approval_id"], targets=body["targets"], review=body["review"],
                at=body.get("at", ""), track=body.get("track", False), auto_check=body.get("auto_check", False),
                video_sha256=body.get("video", {}).get("sha256", ""))


def scope(store):
    return dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])


def check(client, store, body, code=200):
    response = client.post(PATH + "/approval-status", params=scope(store), json=body)
    assert response.status_code == code, response.text
    return response.json()


def counts(store):
    with store.connection() as db:
        return tuple(db.execute("""SELECT (SELECT count(*) FROM commands WHERE kind='site_publish'),
                                  (SELECT count(*) FROM write_permits),
                                  (SELECT coalesce(sum(amount),0) FROM directory.charges WHERE kind='publish'),
                                  (SELECT count(*) FROM objects WHERE kind='site_release')""").fetchone())


def test_readback_after_disconnect_identifies_only_the_exact_approval_after_worker_progress(topic, client):
    assert sites.catalog(topic, POST)["approval_protocol"] == 1
    body = approval(topic, "douyin", "bilibili", track=True, auto_check=True)
    status = probe(body)
    assert check(client, topic, status) == {"state": "unconfirmed"}
    response = client.post(PATH, params=scope(topic), json=body)
    assert response.status_code == 200, response.text
    expected = sorted(r["id"] for r in response.json()["releases"])
    cmd = distribution.claim(topic)
    distribution.prepare(topic, cmd)
    distribution.permit(topic, cmd)
    topic.acknowledge(cmd["id"], "web", {"state": "unknown", "submitted": True}, write_attempt=cmd["write_attempt"])
    before = counts(topic)
    assert before == (2, 2, 2, 2)  # Upload and final submission each have a permit.
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits WHERE operation='site.publish'").fetchone()[0] == 1
    for _ in range(2):
        result = check(client, topic, status)
        assert result == {"state": "recorded", "releases": expected}
    assert client.post(PATH, params=scope(topic), json=body).status_code == 400
    assert counts(topic) == before
    assert "approval_id" not in str(sites.catalog(topic, POST))
    assert "approval_id" not in str(cmd["payload"])


def test_receipt_cannot_be_reused_for_a_different_order_or_another_topic(topic, client):
    original = approval(topic, "douyin")
    sites.change(topic, POST, original)
    with pytest.raises(ValueError):
        sites.change(topic, POST, approval(topic, "bilibili"))
    before = counts(topic)
    status = probe(original)
    for mutation in (dict(track=True), dict(auto_check=True), dict(at="2030-10-01T00:00:00Z"),
                     dict(video_sha256="b"*64), dict(review="c"*64), dict(targets={"douyin": "d"*64})):
        assert check(client, topic, dict(status, **mutation)) == {"state": "conflict"}
    for mutation in (dict(approval_id=""), dict(track=1), dict(confirmed=True), dict(video={}), dict(targets={})):
        check(client, topic, dict(status, **mutation), 400)
    other = topic.workspace.create("独立主题", business=topic.scope["business_id"])
    separate = topic.workspace.store(other["business_id"], other["topic_id"])
    assert check(client, separate, status) == {"state": "unconfirmed"}
    assert counts(topic) == before == (1, 0, 1, 1)


def test_two_windows_cannot_create_different_approvals_with_one_id(topic):
    gate = Barrier(2)
    requests = [approval(topic, site) for site in ("douyin", "bilibili")]

    def submit(request):
        gate.wait(timeout=10)
        try:
            sites.change(topic, POST, request)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, requests)) == [False, True]
    assert counts(topic) == (1, 0, 1, 1)


def test_receipt_storage_failure_rolls_back_every_site_and_the_daily_charge(topic, client):
    request = approval(topic, "douyin", "bilibili")
    with topic.connection() as db:
        db.execute("""CREATE TRIGGER reject_receipt BEFORE INSERT ON objects WHEN NEW.kind='site_approval_receipt'
                      BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        sites.change(topic, POST, request)
    assert check(client, topic, probe(request)) == {"state": "unconfirmed"}
    assert counts(topic) == (0, 0, 0, 0)
    assert not distribution.claim(topic)


def test_cancelled_schedule_keeps_its_receipt_without_storing_the_video_twice(topic, client):
    def box(kind, contents):
        return (len(contents) + 8).to_bytes(4, "big") + kind + contents

    movie = (box(b"ftyp", b"isom") + box(b"moov", box(b"trak", box(b"mdia", box(b"hdlr", bytes(8)+b"vide"))))
             + box(b"mdat", b"local-preview"))
    video = dict(authorized=True, name="tea.mp4", sha256=hashlib.sha256(movie).hexdigest(),
                 data=base64.b64encode(movie).decode())
    request = approval(topic, "weibo", video=video, at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    row, = sites.change(topic, POST, request)["releases"]
    sites.change(topic, POST, dict(action="cancel", release=row["id"], revision=row["revision"]))
    with pytest.raises(ValueError):
        sites.change(topic, POST, approval(topic, "weibo"))
    assert check(client, topic, probe(request)) == {"state": "recorded", "releases": [row["id"]]}
    with topic.connection() as db:
        raw, = db.execute("SELECT data FROM objects WHERE kind='site_approval_receipt'").fetchone()
        saved = json.loads(raw)
        assert set(saved) == {"proof", "releases", "business_id", "topic_id"}
        assert {k: saved[k] for k in scope(topic)} == scope(topic)
        assert all(value not in raw for value in (video["name"], video["data"], row["title"]))
        assert not db.execute("SELECT 1 FROM site_clips").fetchone()
    assert counts(topic) == (0, 0, 0, 1)


def test_old_client_or_partial_data_never_counts_as_a_matching_receipt(topic, client):
    old = approval(topic, "douyin")
    sites.change(topic, POST, {k: v for k, v in old.items() if k != "approval_id"})
    assert check(client, topic, probe(old)) == {"state": "unconfirmed"}
    fresh = approval(topic, "bilibili", "weibo", token="b")
    sites.change(topic, POST, fresh)
    before = counts(topic)
    assert check(client, topic, probe(fresh))["state"] == "recorded"
    with topic.connection() as db:
        db.execute("""UPDATE objects SET data=json_set(data,'$.account_id','different')
                      WHERE kind='site_release' AND json_extract(data,'$.site')='weibo'""")
    assert check(client, topic, probe(fresh)) == {"state": "conflict"}
    assert counts(topic) == before


def test_recovery_does_not_depend_on_a_new_approval_offer_or_a_live_login(topic, client):
    body = approval(topic, "douyin", at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    row, = sites.change(topic, POST, body)["releases"]
    distribution.observe(topic, "douyin", account="other")
    before = counts(topic)
    original = check(client, topic, probe(body))
    assert original == {"state": "recorded", "releases": [row["id"]]}
    wrong = client.post("/content/wrong/distribution/approval-status", params=scope(topic), json=probe(body))
    assert wrong.json() == {"state": "conflict"}
    assert counts(topic) == before == (0, 0, 0, 1)


def test_receipt_validation_happens_before_any_release_or_charge(topic, client):
    original = approval(topic, "douyin", "bilibili")
    for invalid in (dict(approval_id=None), dict(approval_id="b"*31), dict(auto_check="yes"), dict(track=1)):
        response = client.post(PATH, params=scope(topic), json=dict(original, **invalid))
        assert response.status_code == 400
    assert check(client, topic, probe(original)) == {"state": "unconfirmed"}
    assert counts(topic) == (0, 0, 0, 0)

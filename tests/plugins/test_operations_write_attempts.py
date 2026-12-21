"""Negotiated external writes have a single, durable grant per approved effect."""
import base64
import json
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from starlette.testclient import TestClient

from plugins.operations import login_status, workspace_broker
from plugins.operations.business_run import permit_submit
from plugins.operations.content_release import fingerprint
from plugins.operations.policy import DEFAULT
from plugins.operations.workspaces import Workspaces

NOTE = "a" * 24
REFERENCE = {"note_id": NOTE, "url": "https://www.xiaohongshu.com/explore/" + NOTE}


def poll(store, worker="web", **options):
    return workspace_broker.poll(store.workspace, store.scope["account"], worker, False,
                                 read_protocol=2, write_protocol=1, **options)


def queue(store):
    image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    asset = store.add_asset("cover.png", base64.b64decode(image), True)
    content = {"id": "approved", "title": "测试标题", "body": "公开正文", "asset_ids": [asset]}
    store.put("content", content, content["id"])
    store.put("content_release", {"content_id": content["id"], "content_revision": fingerprint(content),
              "version": 1, "revision": 1, "state": "scheduled", "reviewer": "human", "account_id": "me",
              "account_scope": store.scope["account"], "publish_at": "2020-01-01T00:00:00Z"}, "content-release:approved")
    action = {"kind": "publish", "account_id": "me", "target": "draft", "content": content, "release_revision": 1}
    return store.reserve_action(action, 1)


@pytest.fixture
def topic(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Workspaces().store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="投稿", goal="验证单次许可", account_id="me")
    policy["modules"]["publish"] = True
    store.configure(policy, 0)
    store.claim("web", busy=True)
    login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": "logged_in", "account_id": "me"})
    assert queue(store)
    return store


def grant(store, command, worker="web", **extra):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return permit_submit(store, db, command["id"], worker, store.scope["run_epoch"],
                             **{"write_attempt": command["write_attempt"], **extra})


def test_one_claim_and_one_grant_across_concurrent_workers_and_restart(topic):
    names = ("web", "second-window")
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(lambda name: poll(topic, name), names))
    [(winner, command)] = [(name, r["command"]) for name, r in zip(names, replies) if r["command"]]
    [loser] = [r for r in replies if not r["command"]]
    assert "占用" in loser["write_block"]
    attempt = command["write_attempt"]
    assert attempt["generation"] == 1 and attempt["fence"] > 0
    assert "account" not in attempt

    def request(_):
        try:
            return grant(topic, command, winner)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        permits = list(workers.map(request, range(2)))
    [permit] = [p for p in permits if p]
    assert permit["attempt_id"] == attempt["id"] and permit["operation"] == "publish.post"
    assert time.time() < permit["expires"] <= command["expires"]
    with pytest.raises(ValueError):
        grant(Workspaces().store(), command, winner)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM operator.submissions").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1


@pytest.mark.parametrize("change", ["generation", "fence", "id", "worker", "missing", "stale", "lease", "logout", "takeover"])
def test_changed_owner_cannot_consume_a_write(topic, change):
    claimed = poll(topic)["command"]
    attempt = dict(claimed["write_attempt"])
    if change in ("generation", "fence", "id"):
        attempt[change] = True
    if change == "missing":
        attempt = None
    if change == "stale":
        poll(topic, wake_only=True)
        poll(topic)
    if change == "lease":
        with topic.workspace.connection() as db:
            db.execute("UPDATE account_leases SET command_id='replacement'")
    if change == "logout":
        login_status.observe(topic, {"platform": "xiaohongshu", "worker": "web", "state": "logged_out"})
    if change == "takeover":
        from plugins.operations import readiness
        readiness.takeover(topic, "viewer", True)
        readiness.takeover(topic, "viewer", False)
    with pytest.raises(ValueError):
        grant(topic, claimed, "wrong" if change == "worker" else "web", write_attempt=attempt)
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("granted", [False, True])
def test_replacement_window_never_retires_an_inflight_write_as_a_read(topic, granted, monkeypatch):
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    command = poll(topic)["command"]
    if granted:
        grant(topic, command)
    later = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: later)
    reply = poll(topic, "replacement")
    assert not reply["command"] and reply["write_block"]
    assert topic.command(command["id"])["state"] == "running"
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(granted)
        for table in ("principal_leases", "account_leases"):
            assert db.execute(f"SELECT command_id FROM directory.{table}").fetchone()[0] == command["id"]


def test_lost_verification_releases_account_without_changing_the_original_or_scheduling_a_write(topic, monkeypatch):
    from plugins.operations import action_details, review_queue
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    command = poll(topic)["command"]
    grant(topic, command)
    topic.acknowledge(command["id"], "web", {"state": "submitted", "submitted": True,
                      "url": REFERENCE["url"], "evidence": "已提交待核对",
                      "publication": {"execution": "submitted", "platform": "unknown", "content": "unknown"}},
                      write_attempt=command["write_attempt"])
    verification = poll(topic)["command"]
    assert verification["kind"] == "verify"
    action = verification["payload"]["verification_action_id"]
    with topic.connection() as db:
        original = tuple(db.execute("SELECT state,result FROM actions WHERE id=?", (action,)).fetchone())
    later = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: later)
    reply = workspace_broker.poll(topic.workspace, topic.scope["account"], "replacement", True, read_protocol=2)
    assert not reply["command"]
    assert topic.command(verification["id"])["state"] == "done"
    detail = action_details.detail(topic, action)
    assert detail["tracking"]["state"] == "needs_attention" and not detail["can_retry"]
    assert "断开" in detail["issue"]["help"] and "不重发" in detail["issue"]["help"]
    with topic.connection() as db:
        assert tuple(db.execute("SELECT state,result FROM actions WHERE id=?", (action,)).fetchone()) == original
        assert not db.execute("SELECT * FROM directory.account_leases").fetchone()
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
    assert not poll(topic, "replacement")["command"]
    retry = review_queue.request_check(topic, action)["command_id"]
    assert retry != verification["id"] and poll(topic, "replacement")["command"]["id"] == retry
    with pytest.raises(ValueError):
        topic.acknowledge(verification["id"], "web", {"state": "published", "evidence": "旧回执"})
    assert topic.command(retry)["state"] == "running"


def test_lost_grant_response_is_unknown_and_cannot_be_downgraded_or_reissued(topic):
    command = poll(topic)["command"]
    grant(topic, command)
    attempt = command["write_attempt"]
    result = {"state": "blocked", "submitted": False, "dispatch_state": "read_only", "error": "lost response"}
    for wrong in [None, {}, {**attempt, "fence": 0}]:
        with pytest.raises(ValueError):
            topic.acknowledge(command["id"], "web", dict(result), write_attempt=wrong)
    for _ in range(2):
        topic.acknowledge(command["id"], "web", dict(result), write_attempt=attempt)
    receipt = topic.command(command["id"])["result"]
    assert receipt["state"] == "unknown" and receipt["submitted"] is True
    assert receipt["dispatch_state"] == "submission_started"
    with pytest.raises(ValueError):
        grant(topic, command)
    with topic.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "unknown"
        assert not db.execute("SELECT 1 FROM commands WHERE state='queued' AND kind!='verify'").fetchone()


def test_expired_permitted_publish_accepts_late_evidence_without_releasing_a_new_lease(topic):
    command = poll(topic)["command"]
    attempt = command["write_attempt"]
    grant(topic, command)
    with topic.connection() as db:
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
    assert topic.command(command["id"])["state"] == "unknown"
    with topic.workspace.connection() as db:
        db.execute("INSERT INTO account_leases VALUES (?,?,?,?,?)",
                   (topic.scope["account"], topic.scope["id"], "web", "newer", time.time() + 60))
    proof = {**REFERENCE, "state": "published", "evidence": "original post id", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    for _ in range(2):
        topic.acknowledge(command["id"], "web", deepcopy(proof), write_attempt=attempt)
    with topic.connection() as db:
        assert db.execute("SELECT command_id FROM directory.account_leases").fetchone()[0] == "newer"
        row = db.execute("SELECT state,result FROM actions").fetchone()
        assert row["state"] == "published" and json.loads(row["result"])["late_receipt"]


def test_private_http_negotiates_and_fences_claim_permit_and_ack(topic):
    from hermes_cli import web_server

    scope = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]}
    base = "/api/plugins/operations"
    poll_path = base + "/workspaces/worker/poll"
    body = {"account_id": topic.scope["account"], "worker": "web", "read_protocol": 2, "write_protocol": 1}
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        for bad in (True, 0, 2, "1"):
            assert client.post(poll_path, json={**body, "write_protocol": bad}).status_code == 400
        command = client.post(poll_path, json=body).json()["command"]
        permit = {"id": command["id"], "worker": "web", "epoch": topic.scope["run_epoch"]}
        path = base + "/worker/submit-permit"
        assert client.post(path, params=scope, json=permit).status_code == 400
        permit["write_attempt"] = command["write_attempt"]
        reply = client.post(path, params=scope, json=permit)
        assert reply.status_code == 200, reply.text
        assert reply.json()["permit"]["attempt_id"] == command["write_attempt"]["id"]
        assert client.post(path, params=scope, json=permit).status_code == 400
        ack = {"id": command["id"], "worker": "web", "result": {"state": "unknown", "submitted": True}}
        path = base + "/worker/ack"
        assert client.post(path, params=scope, json=ack).status_code == 400
        assert client.post(path, params=scope, json={**ack, "write_attempt": command["write_attempt"]}).status_code == 200


def test_unknown_ack_accepts_original_late_publish_once_and_keeps_prior_observation(topic):
    command = poll(topic)["command"]
    attempt = command["write_attempt"]
    grant(topic, command)
    lost = {"state": "unknown", "error": "response lost", "submitted": True}
    proof = {**REFERENCE, "state": "published", "evidence": "verified original", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    for event in (lost, proof, lost, proof):
        topic.acknowledge(command["id"], "web", deepcopy(event), write_attempt=attempt)
    assert topic.command(command["id"])["result"]["late_receipt"]
    from plugins.operations.action_details import detail
    action = detail(topic, topic.command(command["id"])["action_id"])
    assert action["state"] == "published" and not action["can_retry"]
    [history] = action["write_attempts"]
    assert [item["outcome"] for item in history["receipts"]] == ["unknown", "published"]
    assert len(history["permits"]) == 1 and attempt["id"] not in json.dumps(history)
    assert not action["tracking"].get("next_check_at")
    with topic.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "published"
        assert db.execute("SELECT count(*) FROM write_receipts").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1


def test_success_without_a_permit_cannot_settle_a_publish(topic):
    command = poll(topic)["command"]
    with pytest.raises(ValueError, match="许可"):
        topic.acknowledge(command["id"], "web", {"state": "published", "evidence": "arbitrary"},
                          write_attempt=command["write_attempt"])
    assert topic.command(command["id"])["state"] == "running"


@pytest.mark.parametrize("reference", [{}, {**REFERENCE, "note_id": "b" * 24}, {**REFERENCE, "url": "https://other.invalid/"}])
def test_a_late_success_needs_one_consistent_platform_reference(topic, reference):
    command = poll(topic)["command"]
    grant(topic, command)
    proof = command["write_attempt"]
    topic.acknowledge(command["id"], "web", {"state": "unknown"}, write_attempt=proof)
    result = {**reference, "state": "published", "evidence": "ambiguous", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    with pytest.raises(ValueError):
        topic.acknowledge(command["id"], "web", result, write_attempt=proof)
    with topic.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "unknown"


def test_switch_business_blocks_an_inflight_grant(topic):
    command = poll(topic)["command"]
    topic.workspace.create("其他业务")
    with pytest.raises(ValueError, match="轮次"):
        grant(topic, command)
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_reconnecting_cannot_downgrade_or_write_through_an_old_endpoint(topic):
    workspace_broker.poll(topic.workspace, topic.scope["account"], "web", True, read_protocol=2, write_protocol=1)
    with pytest.raises(ValueError, match="已协商"):
        topic.claim("web")
    command = poll(topic)["command"]
    assert command["write_attempt"]


def test_same_principal_lease_blocks_another_slot_even_if_its_own_slot_is_idle(topic):
    with topic.workspace.connection() as db:
        db.execute("INSERT INTO accounts(id,identity) VALUES ('other','me')")
        db.execute("""INSERT INTO principal_leases(platform,principal,account,topic,worker,command_id,expires)
                      VALUES ('xiaohongshu','me','other','old-topic','other-worker','existing',?)""", (time.time() + 90,))
    blocked = poll(topic)
    assert "占用" in blocked["write_block"] and "write_owner" not in blocked
    assert poll(topic)["command"] is None
    with topic.workspace.connection() as db:
        db.execute("UPDATE principal_leases SET expires=0")
    assert poll(topic)["command"]["write_attempt"]["fence"] > 1


@pytest.mark.parametrize("change", ["content", "release", "revoked", "shared", "replaced", "policy"])
def test_permissions_are_rechecked_after_prepare_before_the_single_grant(topic, change):
    command = poll(topic)["command"]
    with topic.connection() as db:
        if change == "content":
            db.execute("UPDATE objects SET data=json_set(data,'$.body','updated') WHERE kind='content'")
        if change == "release":
            db.execute("UPDATE objects SET data=json_set(data,'$.state','cancelled') WHERE kind='content_release'")
        if change == "revoked":
            db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE kind='asset'")
        if change == "shared":
            assert db.execute("UPDATE directory.resources SET data=json_set(data,'$.revoked',1) WHERE kind='asset'").rowcount
        if change == "replaced":
            db.execute("UPDATE objects SET data=json_set(data,'$.sha256','changed') WHERE kind='asset'")
        if change == "policy":
            db.execute("UPDATE settings SET version=version+1")
    with pytest.raises(ValueError):
        grant(topic, command)
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM operator.submissions").fetchone()[0] == 0

"""Topic-local action outcomes. Neither observation nor a late proof can authorize another write."""
from datetime import datetime, UTC, timedelta
import json

from starlette.testclient import TestClient

from plugins.operations import attention, service
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.test_operations import action, enable

topic = writes.topic


def summary(store, day=""):
    from plugins.operations.execution.quality import report
    return report(store, day)


def unknown(store):
    command = writes.poll(store)["command"]
    writes.grant(store, command)
    store.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True},
                      write_attempt=command["write_attempt"])
    return command


def test_replayed_late_proof_counts_one_success_with_no_phantom_check(topic):
    command = unknown(topic)
    initial = summary(topic)
    group, = initial["groups"]
    assert group["total"] == group["claimed"] == group["unresolved"] == 1
    assert group["confirmed"] == group["checks"] == 0 and group["success_ratio"] == 0
    assert initial["pending"]["oldest"]["seconds"] >= 0
    assert initial["pending"]["total"] == attention.listing(topic, "unverified")["total"] == 1
    proof = {**writes.REFERENCE, "state": "published", "evidence": "private-proof", "publication": {
        "execution": "verified", "platform": "published", "content": "matched"}}
    for _ in range(2):
        topic.acknowledge(command["id"], "web", dict(proof), write_attempt=command["write_attempt"])
    after = summary(Workspaces().store())
    group, = after["groups"]
    assert group["total"] == group["claimed"] == group["confirmed"] == group["late"] == 1
    assert group["success_ratio"] == 1 and group["checks"] == 0
    assert after["pending"]["total"] == 0 and after["pending"]["oldest"] is None
    assert "private-proof" not in str(after) and command["write_attempt"]["id"] not in str(after)


def test_first_verification_measures_claim_not_queue_and_survives_manual_conclusion(topic):
    command = unknown(topic)
    identity = topic.command(command["id"])["action_id"]
    before, = attention.listing(topic, "unverified")["items"]
    assert before["timing"]["first_check_seconds"] is None
    first = writes.poll(topic)["command"]
    assert first["kind"] == "verify"
    current, = attention.listing(topic, "unverified")["items"]
    delay = current["timing"]["first_check_seconds"]
    assert delay is not None and delay >= 0
    topic.acknowledge(first["id"], "web", {"state": "unknown", "error": "验收页离线"})
    service.resolve_action(topic, identity, "published", "私有核对说明")
    result = summary(topic)
    group, = result["groups"]
    assert group["manual"] == group["checks"] == group["confirmed"] == 1
    assert group["first_check_median_seconds"] == delay
    assert group["late"] == 0 and "私有核对说明" not in str(result)


def test_no_worker_no_success_denominator_and_no_side_effect_from_inspection(topic):
    with topic.connection() as db:
        identity = db.execute("SELECT id FROM actions").fetchone()[0]
    service.cancel_action(topic, identity)
    group, = summary(topic)["groups"]
    assert group["cancelled"] == group["total"] == 1
    assert group["claimed"] == 0 and group["success_ratio"] is None
    with topic.connection() as db:
        assert list(map(tuple, db.execute("SELECT state,worker FROM commands"))) == [("cancelled", None)]
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_phone_takeover_is_a_blocked_attempt_not_a_missing_receipt(topic):
    from plugins.operations import phone_control
    from tests.plugins.test_operations_phone_control import request
    hold = request(topic)
    assert phone_control.control(topic.workspace, hold)["state"] == "held"
    assert phone_control.control(topic.workspace, {"action": "release", "id": hold["id"]})["state"] == "released"
    assert not writes.poll(topic)["command"]
    group, = summary(topic)["groups"]
    assert group["total"] == group["blocked"] == group["takeover"] == 1
    assert group["claimed"] == group["unresolved"] == 0 and group["success_ratio"] is None


def test_expired_claim_starts_a_clock_without_a_modern_write_receipt(topic):
    command = writes.poll(topic)["command"]
    with topic.connection() as db:
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
    assert topic.command(command["id"])["state"] == "unknown"
    before = summary(topic)
    assert before["pending"]["oldest"]["id"] == topic.command(command["id"])["action_id"]
    assert before["groups"][0]["claimed"] == before["groups"][0]["unknown"] == 1
    with topic.connection() as db:
        assert not db.execute("SELECT 1 FROM write_receipts").fetchone()


def test_disjoint_platforms_and_all_pages_contribute_without_leaking_private_fields(tmp_path):
    store = Workspaces(tmp_path).store()
    day = local_day(store.policy()[1])
    with store.connection() as db:
        for n in range(30):
            data = json.dumps({"platform": "zhihu" if n else "xiaohongshu", "text": "secret reply"})
            db.execute("INSERT INTO actions VALUES (?,?,1,'reply',?,'queued',?,'{}',?)",
                       (str(n), day, str(n), data, datetime.now(UTC).isoformat()))
            db.execute("UPDATE actions SET state='unknown' WHERE id=?", (str(n),))
    status = summary(store)
    page = attention.listing(store, "unverified")
    assert page["next"] and len(page["items"]) == 25
    assert status["pending"]["total"] == page["total"] == 30
    assert {g["platform"]: g["total"] for g in status["groups"]} == {"xiaohongshu": 1, "zhihu": 29}
    assert "secret reply" not in str(status)


def test_pending_spans_days_but_manual_checks_and_denominators_are_scoped(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Workspaces().store()
    version, policy = enable(store)
    today = local_day(policy)
    other = (datetime.fromisoformat(today) - timedelta(days=1)).date().isoformat()
    identity = store.reserve_action(action(), version, other)
    claimed = store.claim("desktop")
    store.acknowledge(claimed["id"], "desktop", {"state": "unknown"})
    result = summary(store, today)
    assert not result["groups"] and result["pending"]["oldest"]["id"] == identity
    previous = summary(store, other)
    group, = previous["groups"]
    assert group["kind"] == "comment" and group["unresolved_ratio"] == 1
    service.resolve_action(store, identity, "confirmed", "核对完毕")
    group, = summary(store, other)["groups"]
    assert group["checks"] == group["manual"] == group["confirmed"] == 1


def test_legacy_release_does_not_invent_wait_time_or_merge_content_and_publication(tmp_path):
    store = Workspaces(tmp_path).store()
    day = local_day(store.policy()[1])
    with store.connection() as db:
        for key, platform in [("live", "published"), ("pending", "reviewing")]:
            result = {"evidence": "private", "publication": {
                "execution": "verified", "platform": platform, "content": "incomplete"}}
            db.execute("INSERT INTO actions VALUES (?,?,1,'publish',?,'submitted','{}',?,?)",
                       (key, day, key, json.dumps(result), datetime.now(UTC).isoformat()))
    stats = summary(store)
    group, = stats["groups"]
    assert group["confirmed"] == 0 and group["content_pending"] == group["unresolved"] == 1
    assert group["unresolved_ratio"] == .5 and group["first_check_median_seconds"] is None
    assert stats["pending"] == {"total": 1, "untimed": 1, "oldest": None}


def test_execution_quality_requires_private_session_and_never_exposes_account_or_message(topic):
    from hermes_cli import web_server

    unknown(topic)
    path = "/api/plugins/operations/execution-quality"
    other = topic.workspace.create("另一个主题", business=topic.scope["business_id"])
    scope = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]}
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get(path, params=scope)
        assert response.status_code == 200 and response.json()["pending"]["total"] == 1
        assert all(key not in response.text for key in ("account_id", "worker", "公开正文", "测试标题"))
        assert client.get(path, params={**scope, "day": "today"}).status_code == 400
        empty = client.get(path, params={**scope, "topic_id": other["topic_id"]}).json()
        assert empty["pending"]["total"] == 0 and not empty["groups"]

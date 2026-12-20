"""Public cumulative counters follow a confirmed post. Only the original read attempt may save them."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from starlette.testclient import TestClient

from plugins.operations import action_details, phone_control, service
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_write_attempts as writes
from tests.plugins.test_operations_phone_control import request as hold_request

topic = writes.topic


def publish(store):
    command = writes.poll(store)["command"]
    writes.grant(store, command)
    result = {**writes.REFERENCE, "state": "published", "evidence": "not a counter",
              "publication": {"execution": "verified", "platform": "published", "content": "matched"}}
    store.acknowledge(command["id"], "web", result, write_attempt=command["write_attempt"])
    action = store.command(command["id"])["action_id"]
    version, policy = store.policy()
    policy["modules"]["analytics"] = True
    store.configure(policy, version)
    return action


def sample(store, action):
    from plugins.operations.execution import publication_metrics
    return publication_metrics.request(store, action, {"note_id": writes.NOTE})


def receipt(**changes):
    return {"state": "measured", "account_id": "me", "note_id": writes.NOTE,
            "observed_at": datetime.now(UTC).isoformat(), "counts": {"likes": 0, "comments": 7}, **changes}


def claim(store, action):
    sample(store, action)
    command = writes.poll(store)["command"]
    assert command["intent"] == "publication.metrics" and "write_attempt" not in command
    assert command["payload"]["note_id"] == writes.NOTE
    return command


def ack(store, command, result):
    store.acknowledge(command["id"], "web", result, read_attempt=command["read_attempt"])


def detail(store, action):
    return action_details.detail(store, action)["web_metrics"]


def test_measure_once_per_gesture_and_keep_prior_evidence_separate_from_manual_imports(topic):
    action = publish(topic)
    service.add_record(topic, "metric", {"id": "imported", "day": "2026-12-19", "name": "点赞",
        "definition": "累计", "source": "网页", "surface": "web", "observed_at": datetime.now(UTC).isoformat(),
        "publication_id": writes.NOTE, "value": 999, "action_id": action})
    assert not detail(topic, action)["samples"]
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: sample(topic, action), range(2)))
    assert replies[0] == replies[1]
    assert detail(topic, action)["status"] == "queued"
    assert topic.claim("legacy") is None
    command = writes.poll(topic)["command"]
    assert detail(topic, action)["status"] == "running"
    from plugins.operations.business_run import permit_submit
    with topic.connection() as db, pytest.raises(ValueError):
        permit_submit(topic, db, command["id"], "web", topic.scope["run_epoch"],
                      write_attempt=command["read_attempt"])
    value = receipt()
    for _ in range(2):
        ack(topic, command, value)
    fresh = Workspaces().store()
    first, = detail(fresh, action)["samples"]
    assert first["counts"] == {"likes": 0, "comments": 7}
    assert first["surface"] == "web" and first["note_id"] == writes.NOTE and first["received_at"]
    assert all(key not in str(first) for key in ("secret", "account_id", "endpoint", "worker", "imported"))
    second = claim(fresh, action)
    ack(fresh, second, receipt(counts={"saves": 3}))
    latest = detail(fresh, action)
    assert latest["status"] == "measured" and latest["samples"][0]["counts"] == {"saves": 3}
    assert latest["samples"][1] == first
    from plugins.operations.analysis_data import operational_metrics
    from plugins.operations.policy import local_day
    from plugins.operations.report import _consumption
    from plugins.operations.run_scope import ReportScope
    day = local_day(fresh.policy()[1], datetime.fromisoformat(latest["samples"][0]["observed_at"]))
    metrics = operational_metrics(fresh, {"start": day, "end": day})
    rows = [m for m in metrics if m["id"].startswith("sample:")]
    assert [m["value"] for m in rows] == [None, 3, None]
    assert all(not m["model_allowed"] and m["visibility"] == "internal" for m in rows)
    assert not any(m.get("window_hours") for m in rows)
    assert "累计收藏 · 3次" in str(_consumption(ReportScope(fresh, day), 0, 1))
    fresh.manual_run_id = "unrelated-batch"
    assert "累计收藏" not in str(_consumption(ReportScope(fresh, day), 0, 0))
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands WHERE state!='done'").fetchone()


@pytest.mark.parametrize("bad", [
    {"account_id": "other"}, {"note_id": "b" * 24}, {"counts": {}}, {"counts": {"likes": True}},
    {"counts": {"likes": -1}}, {"counts": {"views": 9}}, {"counts": {"saves": "1.5万"}},
    {"counts": {"likes": 2**54}}, {"observed_at": "2000-01-01T00:00:00Z"},
    {"observed_at": "2099-01-01T00:00:00Z"}, {"observed_at": "2026-12-20T08:00:00"},
    {"url": "https://example.org/?private"}, {"state": "published"}, {"text": "irrelevant private body"},
])
def test_bad_read_cannot_change_publication_or_counters(topic, bad):
    action = publish(topic)
    command = claim(topic, action)
    with pytest.raises(ValueError):
        ack(topic, command, receipt(**bad))
    assert not detail(topic, action)["samples"]
    assert action_details.detail(topic, action)["state"] == "published"


def test_phone_takeover_invalidates_the_read_even_after_release(topic):
    action = publish(topic)
    command = claim(topic, action)
    hold = hold_request(topic)
    phone_control.control(topic.workspace, hold)
    phone_control.control(topic.workspace, {"action": "release", "id": hold["id"]})
    with pytest.raises(ValueError):
        ack(topic, command, receipt())
    assert not detail(topic, action)["samples"]
    assert topic.command(command["id"])["state"] == "done"


def test_private_action_endpoint_derives_target_and_rechecks_rule_at_receipt(topic):
    from hermes_cli import web_server
    action = publish(topic)
    path = f"/api/plugins/operations/actions/{action}/sample"
    params = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]}
    with TestClient(web_server.app) as client:
        body = {"note_id": writes.NOTE}
        assert client.post(path, json=body, params=params).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        for bad in ({}, {"note_id": "other"}, {**body, "url": writes.REFERENCE["url"]}):
            assert client.post(path, json=bad, params=params).status_code == 400
        assert client.post(path, json=body, params=params).status_code == 200
        command = writes.poll(topic)["command"]
        with pytest.raises(ValueError):
            topic.acknowledge(command["id"], "web", receipt())
        version, policy = topic.policy()
        policy["modules"]["analytics"] = False
        topic.configure(policy, version)
        with pytest.raises(ValueError):
            ack(topic, command, receipt())
        assert client.post(path, json=body, params=params).status_code == 400
        assert not detail(topic, action)["samples"]


def test_unknown_or_manual_only_publication_is_not_an_automatic_source(topic):
    command = writes.poll(topic)["command"]
    writes.grant(topic, command)
    topic.acknowledge(command["id"], "web", {"state": "unknown"}, write_attempt=command["write_attempt"])
    action = topic.command(command["id"])["action_id"]
    with pytest.raises(ValueError):
        sample(topic, action)
    service.resolve_action(topic, action, "published", "operator")
    assert detail(topic, action) is None
    with pytest.raises(ValueError):
        sample(topic, action)

"""Phone-shared counters can be compared but cannot prove publication or become web measurements."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import uuid

import pytest
from starlette.testclient import TestClient

from plugins.operations import action_details, phone_control
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_publication_metrics as web
from tests.plugins.test_operations_phone_control import request as hold_request

topic = web.topic


def send(store, body):
    from plugins.operations.execution.phone_metrics import handle
    return handle(store, body)


def prepare(store, **changes):
    return {"action": "prepare", "account": store.scope["account"], "epoch": store.scope["run_epoch"],
            "note": web.writes.NOTE, "event": str(uuid.uuid4()), "device": "d" * 64, **changes}


def record(store, **changes):
    body = prepare(store, **changes)
    target = send(store, body)
    return {**body, "action": "receive", "binding": target["binding"], "review": target["review"],
            "counts": {"comments": 14, "likes": 0},
            "shared_ms": int(time.time() * 1000) - 1000, "age_ms": 1000, "observed_ms": None}


def samples(store, identity):
    return action_details.detail(store, identity)["web_metrics"]


def test_two_phones_and_web_have_separate_evidence_and_no_new_action(topic):
    identity = web.publish(topic)
    command = web.claim(topic, identity)
    web.ack(topic, command, web.receipt(counts={"comments": 12, "saves": 5}))
    initial = record(topic)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: send(topic, initial), range(2)))
    assert answers == [{"state": "saved"}] * 2
    other = record(topic, device="b" * 64)
    other.update(observed_ms=other["shared_ms"] - 3000, counts={"comments": 16})
    send(topic, other)
    view = samples(Workspaces().store(), identity)
    assert view["samples"][0]["counts"] == {"comments": 12, "saves": 5}
    second, first = view["phone_shares"]
    assert second["observed_at"] and first["observed_at"] is None
    assert first["source"] == "share" and first["counts"] == initial["counts"]
    assert first["phone"] != second["phone"] and first["shared_at"] and first["received_at"]
    assert not any(value in json.dumps(view) for value in (initial["device"], initial["event"], "account_id", "binding"))
    from plugins.operations.execution.publication_metrics import readings
    counts = {m["name"].split("累计")[-1]: m["value"] for m in readings(topic, "2000-01-01", "2099-01-01")}
    assert counts == {"评论": 12, "收藏": 5, "点赞": None}
    with topic.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 2


def test_unmatched_and_stale_shares_cannot_join_a_publication(topic):
    with pytest.raises(ValueError):
        send(topic, prepare(topic))
    identity = web.publish(topic)
    for changes in ({"note": "b" * 24}, {"epoch": False}, {"device": "serial"}, {"account": "wrong"}):
        with pytest.raises(ValueError):
            send(topic, prepare(topic, **changes))
    first = record(topic)
    hold = hold_request(topic)
    phone_control.control(topic.workspace, hold)
    phone_control.control(topic.workspace, {"action": "release", "id": hold["id"]})
    with pytest.raises(ValueError):
        send(topic, first)
    assert samples(topic, identity)["phone_shares"] == []


@pytest.mark.parametrize("changes", [
    {"counts": {"comments": "14"}}, {"counts": {"views": 4}}, {"counts": {"likes": True}},
    {"counts": {"likes": -1}}, {"counts": {"likes": 2**54}}, {"counts": {}},
    {"shared_ms": 10000}, {"shared_ms": 10**400}, {"age_ms": 300001}, {"age_ms": -1}, {"age_ms": True},
    {"observed_ms": 4102444800000}, {"observed_ms": False},
    {"device": "a" * 64}, {"event": str(uuid.uuid4())}, {"url": "https://example.org/secret"},
])
def test_invalid_counter_clock_or_changed_context_is_rejected(topic, changes):
    identity = web.publish(topic)
    with pytest.raises(ValueError):
        send(topic, {**record(topic), **changes})
    assert samples(topic, identity)["phone_shares"] == []


def test_returning_to_the_same_topic_does_not_resurrect_the_counter_review(topic):
    from plugins.operations.dashboard.workspace_api import selection

    identity = web.publish(topic)
    original = record(topic)
    business = topic.scope["business_id"]
    selection(topic.workspace.create("另一个主题", business=business))
    selection({"business_id": business, "topic_id": topic.scope["id"]})
    with pytest.raises(ValueError):
        send(topic, original)
    assert not samples(topic, identity)["phone_shares"]
    assert send(topic, record(topic)) == {"state": "saved"}


def test_capacity_is_not_proof_of_a_previous_save_and_reads_never_use_a_slot(topic):
    identity = web.publish(topic)
    first = record(topic)
    assert send(topic, dict(first, action="receipt")) == {"state": "unknown"}
    assert not samples(topic, identity)["phone_shares"]
    assert send(topic, first) == {"state": "saved"}
    for _ in range(19):
        assert send(topic, record(topic)) == {"state": "saved"}
    last = record(topic)
    assert send(topic, last) == {"state": "full"}
    assert send(topic, dict(last, action="receipt")) == {"state": "unknown"}
    assert send(topic, dict(first, action="receipt")) == {"state": "saved"}
    assert len(samples(topic, identity)["phone_shares"]) == 20


def test_private_route_checks_owner_and_erases_withdrawn_values_on_replay(topic):
    from hermes_cli import web_server
    identity = web.publish(topic)
    item = record(topic)
    path = "/api/plugins/operations/workspaces/phone-metrics"
    params = {"business_id": topic.scope["business_id"], "topic_id": topic.scope["id"]}
    with TestClient(web_server.app) as client:
        assert client.post(path, params=params, json=item).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.post(path, json=item).status_code == 400
        assert client.post(path, params=params, json=item).json() == {"state": "saved"}
        lookup = dict(item, action="receipt")
        assert client.post(path, params=params, json=lookup).json() == {"state": "saved"}
        for patch in ({"counts": {"likes": 9}}, {"device": "e" * 64}, {"binding": "b" * 64}):
            assert client.post(path, params=params, json={**lookup, **patch}).status_code == 400
        assert client.post(path, params=params, json={**item, "counts": {"likes": 7}}).status_code == 400
        saved, = samples(topic, identity)["phone_shares"]
        withdraw = f"/api/plugins/operations/actions/{identity}/withdraw-sample"
        assert client.post(withdraw, params=params, json={"id": saved["id"]}).status_code == 200
        assert client.post(path, params=params, json=lookup).json() == {"state": "withdrawn"}
        assert client.post(path, params=params, json=item).json() == {"state": "withdrawn"}
    assert samples(topic, identity)["phone_shares"] == []
    with topic.connection() as db:
        assert tuple(db.execute("SELECT device,counts,shared_at,observed_at FROM directory.phone_metric_shares").fetchone()) == ("", None, None, None)


def test_permanent_purge_clears_both_observation_sources_but_keeps_publication_history(topic):
    from tests.plugins.test_operations_recycle import change, move
    identity = web.publish(topic)
    web.ack(topic, web.claim(topic, identity), web.receipt())
    send(topic, record(topic))
    assert samples(topic, identity)["phone_shares"]
    receipt = move(topic.workspace, kind="business", business_id=topic.scope["business_id"])
    change(topic.workspace, {"action": "purge", "id": receipt, "confirmed": True})
    with topic.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id=?", (identity,)).fetchone()[0] == "published"
        assert not db.execute("SELECT 1 FROM directory.phone_metric_shares").fetchone()
        assert not db.execute("SELECT 1 FROM publication_samples").fetchone()
        assert not db.execute("SELECT 1 FROM retired_publications").fetchone()

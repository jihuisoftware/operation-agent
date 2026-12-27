"""Hold real SQLite locks until the private poll responds, then verify the original queues."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import sqlite3
from threading import Event

import pytest

from plugins.operations import workspace_broker
from tests.plugins import test_operations_worker_http as worker_http

workers = worker_http.workers


def _locked_poll(client, path, body, locks):
    # The worker uses a ten-second presence window. Keep the locks until after
    # the response, but always release them before joining the client thread.
    with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as stack:
        for filename, mode in locks:
            connection = stack.enter_context(closing(sqlite3.connect(filename)))
            connection.execute("BEGIN " + mode)
        return pool.submit(client.post, path, json=body).result(timeout=3)


@pytest.mark.parametrize("healthy_index", [0, 7], ids=["after_claim", "before_claim"])
def test_locked_topics_share_one_short_wait_and_recover_in_order(workers, healthy_index):
    client, directory, pair, path, body = workers
    stores = list(pair)
    for i in range(6):
        scope = directory.create(f"并行栏目{i}", business=pair[0].scope["business_id"])
        stores.append(directory.store(scope["business_id"], scope["topic_id"]))
    healthy = stores[healthy_index]
    if healthy not in pair:
        version, policy = healthy.policy()
        policy["modules"]["research"] = True
        healthy.configure(dict(policy, enabled=True, paused=False, goal="轮转演练", topic=healthy.scope["name"]), version)
    locked = [s for s in stores if s is not healthy]
    waiting = locked[0].enqueue("account", {})
    ready = healthy.enqueue("account", {})
    locks = [(s.path, "EXCLUSIVE" if i % 2 else "IMMEDIATE") for i, s in enumerate(locked)]
    response = _locked_poll(client, path, body, locks)
    assert response.status_code == 200
    result = response.json()
    assert result["heartbeat_topics"] == [healthy.scope["id"]]
    assert result["heartbeat_issues"]["topics"] == [
        {"topic_id": s.scope["id"], "reason": "busy"} for s in locked
    ]
    assert result["command"]["id"] == ready
    assert not client.post(path, json=dict(body, worker="another")).json()["command"]
    healthy.acknowledge(ready, body["worker"], {"state": "logged_out"})
    resumed = client.post(path, json=body).json()
    assert not resumed.get("heartbeat_issues")
    assert resumed["command"]["id"] == waiting
    locked[0].acknowledge(waiting, body["worker"], {"state": "logged_out"})
    assert not client.post(path, json=body).json()["command"]


@pytest.mark.parametrize("database,mode", [("path", "IMMEDIATE"), ("operator_db", "EXCLUSIVE")])
def test_locked_shared_database_stops_poll_before_any_claim(workers, database, mode):
    client, directory, (a, b), path, body = workers
    ready = a.enqueue("account", {})
    waiting = b.enqueue("account", {})
    response = _locked_poll(client, path, body, [(getattr(directory, database), mode)])
    assert response.status_code == 503 and response.headers["retry-after"] == "1"
    assert a.command(ready)["state"] == b.command(waiting)["state"] == "queued"
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert client.post(path, json=body).json()["command"]["id"] == ready


def test_a_failed_poll_does_not_shorten_a_real_receipt_on_the_same_worker(workers):
    client, directory, (store, _), path, body = workers
    key = store.enqueue("account", {})
    assert client.post(path, json=body).json()["command"]["id"] == key
    started = Event()

    def poll_then_acknowledge():
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            workspace_broker.poll(directory, body["account_id"], body["worker"], True)
        started.set()
        store.acknowledge(key, body["worker"], {"state": "logged_out"})

    with ThreadPoolExecutor(max_workers=1) as pool:
        with closing(sqlite3.connect(directory.path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            pending = pool.submit(poll_then_acknowledge)
            assert started.wait(timeout=4)
            # The same lock outlasts a heartbeat but should not lose a receipt.
            with pytest.raises(TimeoutError):
                pending.result(timeout=2)
        pending.result(timeout=5)
    assert store.command(key)["state"] == "done"
    assert not client.post(path, json=body).json()["command"]

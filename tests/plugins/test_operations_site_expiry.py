"""Recover a timed-out site reply before the next worker heartbeat, with no second send."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Barrier

import pytest
from fastapi import HTTPException

from plugins.operations import messages, site_delivery
from plugins.operations.dashboard import message_api
from tests.plugins import test_operations_site_delivery as delivery
from tests.plugins.test_operations_inbox_drafts import detail
from tests.plugins.test_operations_site_readback import desktop_receipt, one_write, readback


@pytest.fixture
def queued(tmp_path, monkeypatch):
    store, original = delivery.prepare(tmp_path, monkeypatch)
    delivery.send(original)
    return store, original


def timeout(store):
    with store.connection() as db:
        row, = db.execute("""SELECT id FROM commands WHERE kind='message_review'
                           AND state IN ('running','queued')""").fetchall()
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (row["id"],))
        return row["id"]


def request(row, operation):
    return message_api.update(row["id"], dict(operation=operation, revision=row["revision"]))


def test_expired_before_pickup_can_return_to_the_local_draft_without_another_worker(queued):
    store, original = queued
    key = timeout(store)
    expired = detail("douyin")
    assert expired["site_delivery"]["state"] == "cancelled"
    assert expired["site_delivery"]["timeout"] == "pickup"
    with pytest.raises(HTTPException):
        request(expired, "site_verify")
    request(expired, "site_release")
    latest = detail("douyin")
    assert latest["state"] == "manual" and not latest.get("site_delivery")
    assert latest["site_reply"]["text"] == original["site_reply"]["text"]
    assert latest["site_reply"]["review"] != original["site_reply"]["review"]
    with pytest.raises(HTTPException):
        delivery.send(original)
    with pytest.raises(HTTPException):
        request(expired, "site_release")
    assert store.command(key)["result"]["dispatch_state"] == "not_started"
    assert not delivery.claim(store)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


@pytest.mark.parametrize("permitted", [False, True])
def test_expired_claim_is_uncertain_and_allows_exactly_one_fresh_read(queued, permitted):
    store, original = queued
    command = delivery.claim(store)
    if permitted:
        delivery.permit(store, command)
    assert timeout(store) == command["id"]
    expired = detail("douyin")
    assert expired["site_delivery"]["state"] == "unknown"
    assert expired["site_delivery"]["timeout"] == "send"
    with pytest.raises(HTTPException):
        request(expired, "site_release")
    check = readback(store, expired)
    assert store.command(command["id"])["result"]["submitted"] is True
    with pytest.raises(HTTPException):
        request(expired, "site_verify")
    with pytest.raises(HTTPException):
        delivery.send(original)
    with pytest.raises(ValueError):
        delivery.permit(store, check)
    store.acknowledge(check["id"], "web", desktop_receipt())
    assert detail("douyin")["site_delivery"]["state"] == "confirmed"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(permitted)
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


@pytest.mark.parametrize("picked_up", [False, True])
def test_expired_read_never_releases_the_original_reply_and_cannot_replace_a_newer_check(queued, picked_up):
    store, _ = queued
    send = delivery.claim(store)
    delivery.permit(store, send)
    store.acknowledge(send["id"], "web", dict(state="unknown", submitted=True), write_attempt=send["write_attempt"])
    request(detail("douyin"), "site_verify")
    if picked_up:
        assert delivery.claim(store)["intent"] == "site.verify"
    old = timeout(store)
    expired = detail("douyin")
    assert expired["site_delivery"]["timeout"] == "check"
    with pytest.raises(HTTPException):
        request(expired, "site_release")
    check = readback(store, expired)
    assert check["id"] != old and not store.command(old)["result"]["submitted"]
    with pytest.raises(ValueError):
        store.acknowledge(old, "web", desktop_receipt())
    assert detail("douyin")["site_delivery"]["state"] == "checking"
    store.acknowledge(check["id"], "web", desktop_receipt())
    assert detail("douyin")["site_delivery"]["state"] == "confirmed"
    one_write(store)


def test_recovery_is_bound_to_the_selected_comment_and_does_not_sweep_other_commands(queued):
    store, _ = queued
    command = delivery.claim(store)
    delivery.permit(store, command)
    timeout(store)
    other = store.enqueue("account", {"platform": "douyin", "account_id": "123"})
    with store.connection() as db:
        db.execute("UPDATE commands SET expires=0 WHERE id=?", (other,))
    request(detail("douyin"), "site_verify")
    with store.connection() as db:
        untouched = db.execute("SELECT state,result FROM commands WHERE id=?", (other,)).fetchone()
        assert untouched["state"] == "queued" and not json.loads(untouched["result"])
        assert not db.execute("SELECT 1 FROM directory.account_leases WHERE command_id=?", (command["id"],)).fetchone()
        assert not db.execute("SELECT 1 FROM directory.principal_leases WHERE command_id=?", (command["id"],)).fetchone()
    one_write(store)


def test_a_worker_sweeping_the_timeout_first_invalidates_the_visible_revision(queued):
    store, _ = queued
    command = delivery.claim(store)
    delivery.permit(store, command)
    timeout(store)
    earlier = detail("douyin")
    assert store.command(command["id"])["state"] == "unknown"
    with pytest.raises(HTTPException) as conflict:
        request(earlier, "site_verify")
    assert conflict.value.status_code == 409
    current = detail("douyin")
    assert current["revision"] != earlier["revision"] and current["site_delivery"]["timeout"] == "send"
    readback(store, current)
    one_write(store)


def test_two_windows_recovering_one_expired_send_share_a_single_read_only_request(queued):
    store, _ = queued
    command = delivery.claim(store)
    delivery.permit(store, command)
    timeout(store)
    row = detail("douyin")
    barrier = Barrier(2)

    def recover():
        barrier.wait(timeout=10)
        try:
            site_delivery.recheck(store, row["id"], dict(operation="site_verify", revision=row["revision"]))
        except messages.Conflict:
            return "stale"
        return "requested"

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(copy_context().run, recover) for _ in range(2)]
        assert sorted(attempt.result(timeout=20) for attempt in attempts) == ["requested", "stale"]
    with store.connection() as db:
        assert db.execute("""SELECT count(*) FROM commands WHERE kind='message_review'
                           AND json_extract(payload,'$.verify_only')=1""").fetchone()[0] == 1
    check = delivery.claim(store)
    assert check["intent"] == "site.verify" and not check.get("write_attempt")
    store.acknowledge(check["id"], "web", desktop_receipt())
    assert detail("douyin")["site_delivery"]["state"] == "confirmed"
    one_write(store)

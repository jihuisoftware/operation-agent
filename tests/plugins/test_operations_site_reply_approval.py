"""Recover exactly one reviewed comment's local approval, never the website's delivery verdict."""
import json
import sqlite3

from fastapi import Depends, FastAPI, HTTPException
import pytest
from starlette.testclient import TestClient

from plugins.operations import messages
from plugins.operations.dashboard import message_api, workspace_api
from tests.plugins import test_operations_site_delivery as delivery
from tests.plugins import test_operations_site_expiry as expiry
from tests.plugins import test_operations_site_readback as readback


@pytest.fixture
def reviewed(tmp_path, monkeypatch):
    return delivery.prepare(tmp_path, monkeypatch)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(message_api.router, dependencies=[Depends(workspace_api.scope_dependency)])
    with TestClient(app) as session:
        yield session


def lookup(client, store, row, *, receipt=None, code=200):
    query = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"],
                 receipt=receipt if receipt is not None else row["site_reply"]["approval_receipt"])
    response = client.get("/messages/" + row["id"] + "/approval-status", params=query)
    assert response.status_code == code, response.text
    return response.json()


def facts(store):
    with store.connection() as db:
        return tuple(db.execute("""SELECT (SELECT count(*) FROM commands WHERE kind='message_review'),
                           (SELECT count(*) FROM write_permits WHERE operation='reply'),
                           (SELECT coalesce(sum(amount),0) FROM directory.charges WHERE kind='reply'),
                           (SELECT sum(revision) FROM directory.inbound_messages)""").fetchone())


def test_confirmation_is_local_even_after_a_worker_claim_and_read_only_followup(reviewed, client):
    store, row = reviewed
    receipt = row["site_reply"]["approval_receipt"]
    assert len(receipt) == 64 and receipt != row["site_reply"]["review"]
    assert lookup(client, store, row) == {"state": "unconfirmed"}
    delivery.send(row)
    before = facts(store)
    assert before[:3] == (1, 0, 1)
    assert lookup(client, store, row) == {"state": "recorded"}
    assert facts(store) == before
    command = delivery.claim(store)
    assert receipt not in str(command) and row["site_reply"]["review"] not in str(command)
    delivery.permit(store, command)
    store.acknowledge(command["id"], "web", dict(state="unknown", submitted=True),
                      write_attempt=command["write_attempt"])
    pending = delivery.detail("douyin")
    assert pending["site_delivery"]["state"] == "unknown"
    assert "approval_proof" not in str(pending["history"])
    assert lookup(client, store, row) == {"state": "recorded"}
    check = readback.readback(store, pending)
    assert lookup(client, store, row) == {"state": "recorded"}
    store.acknowledge(check["id"], "web", readback.desktop_receipt())
    final = facts(store)
    assert final[:3] == (2, 1, 1)
    assert delivery.detail("douyin")["site_delivery"]["state"] == "confirmed"
    assert lookup(client, store, row) == {"state": "recorded"}
    with pytest.raises(HTTPException):
        delivery.send(row)
    assert facts(store) == final


def test_a_similar_replacement_draft_or_another_topic_cannot_match_the_approval(reviewed, client):
    store, row = reviewed
    message_api.update(row["id"], dict(operation="site_review", revision=row["revision"],
                       review=row["site_reply"]["review"], text="周六上午开放。"))
    updated = delivery.detail("douyin")
    assert row["site_reply"]["approval_receipt"] != updated["site_reply"]["approval_receipt"]
    delivery.send(updated)
    assert lookup(client, store, row) == {"state": "conflict"}
    assert lookup(client, store, updated) == {"state": "recorded"}
    assert lookup(client, store, row, receipt=row["site_reply"]["review"]) == {"state": "conflict"}
    lookup(client, store, row, receipt="not-a-receipt", code=400)
    other = store.workspace.create("第二主题", business=store.scope["business_id"])
    sibling = store.workspace.store(other["business_id"], other["topic_id"])
    assert lookup(client, sibling, row, code=400)["detail"]
    assert facts(store)[:3] == (1, 0, 1)


def test_a_second_explicit_approval_supersedes_the_expired_unclaimed_one(reviewed, client):
    store, row = reviewed
    delivery.send(row)
    expiry.timeout(store)
    assert lookup(client, store, row) == {"state": "recorded"}
    expiry.request(delivery.detail("douyin"), "site_release")
    next_offer = delivery.detail("douyin")
    assert next_offer["site_reply"]["approval_receipt"] != row["site_reply"]["approval_receipt"]
    assert lookup(client, store, next_offer) != {"state": "recorded"}
    delivery.send(next_offer)
    assert lookup(client, store, next_offer) == {"state": "recorded"}
    assert lookup(client, store, row) == {"state": "conflict"}
    assert facts(store)[:3] == (2, 0, 2)


def test_changed_target_or_missing_original_command_cannot_confirm_a_reply(reviewed, client):
    store, row = reviewed
    delivery.send(row)
    with store.connection() as db:
        message = messages.lookup(store, db, row["id"])
        original = json.loads(message["item"])
        db.execute("""UPDATE directory.inbound_messages SET item=json_set(item,'$.reply_target.native','different')
                       WHERE id=?""", (row["id"],))
    assert lookup(client, store, row) == {"state": "conflict"}
    with store.connection() as db:
        db.execute("UPDATE directory.inbound_messages SET item=? WHERE id=?", (json.dumps(original), row["id"]))
        db.execute("DELETE FROM commands WHERE kind='message_review'")
    assert lookup(client, store, row) == {"state": "conflict"}


def test_receipt_and_quota_are_part_of_the_same_write(reviewed, client):
    store, row = reviewed
    with store.workspace.connection() as db:
        db.execute("""CREATE TRIGGER reject_site_approval BEFORE UPDATE OF history ON inbound_messages
                      WHEN json_extract(NEW.history,'$[#-1].event')='site_send'
                      BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        delivery.send(row)
    assert lookup(client, store, row) == {"state": "unconfirmed"}
    assert facts(store)[:3] == (0, 0, 0)


def test_receipt_selector_is_not_authorization_and_a_legacy_send_has_no_inferred_proof(reviewed, client):
    store, row = reviewed
    receipt = row["site_reply"]["approval_receipt"]
    before = facts(store)
    with pytest.raises(HTTPException) as rejected:
        message_api.update(row["id"], dict(operation="site_send", revision=row["revision"],
                                            review=receipt, confirmed=True))
    assert rejected.value.status_code == 409 and facts(store) == before
    delivery.send(row)
    with store.connection() as db:
        db.execute("""UPDATE directory.inbound_messages SET history=json_remove(history, '$[#-1].approval_proof')
                      WHERE id=?""", (row["id"],))
    assert lookup(client, store, row) == {"state": "unconfirmed"}
    assert facts(store)[:3] == (1, 0, 1)


def test_readback_does_not_follow_an_edited_command_or_a_different_account(reviewed, client):
    store, row = reviewed
    delivery.send(row)
    delivery.observe(store, "douyin", "other")
    assert lookup(client, store, row) == {"state": "conflict"}
    delivery.observe(store, "douyin")
    assert lookup(client, store, row) == {"state": "recorded"}
    before = facts(store)
    with store.connection() as db:
        db.execute("""UPDATE commands SET payload=json_set(payload,'$.proposal.reply','另一份答复')
                      WHERE kind='message_review'""")
    assert lookup(client, store, row) == {"state": "conflict"}
    assert facts(store) == before

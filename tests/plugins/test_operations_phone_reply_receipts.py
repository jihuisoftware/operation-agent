"""A display receipt may be recovered while the original phone is still showing the approved reply."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from uuid import uuid4

import pytest

from tests.plugins import test_operations_phone_reply_drafts as drafts

inbox = drafts.inbox


def released(inbox, monkeypatch):
    call, detail, record = drafts.select(inbox, monkeypatch)
    fields = drafts.fields(call)
    prepared = call("prepare", **fields).json()
    text = call("read", **fields, review=prepared["review"]).json()
    digest = hashlib.sha256((text["title"] + "\n" + text["body"]).encode()).hexdigest()
    return call, detail, record, dict(fields, digest=digest)


def test_display_recovery_is_idempotent_and_never_records_a_platform_reply(inbox, monkeypatch):
    call, detail, record, evidence = released(inbox, monkeypatch)
    listed = call("list").json()
    pending, = listed["pending"]
    assert not listed["items"] and pending["revision"] == evidence["revision"]
    assert not any(evidence[k] in str(listed) for k in ("digest", "event", "device"))
    first = call("probe", **evidence).json()
    assert first["state"] == "pending" and "body" not in first
    old = detail()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call("receipt", **evidence).json(), range(2)))
    assert results == [{"state": "displayed"}] * 2
    assert call("probe", **evidence).json()["state"] == "displayed"
    latest = detail()
    assert latest["state"] == "phone_assigned" and latest["phone_reply"]["assigned"]["displayed"]
    assert not latest["phone_reply"]["assigned"]["can_return"]
    assert len(latest["history"]) == len(old["history"]) + 1
    assert all("display_proof" not in e and "display_revision" not in e for e in latest["history"])
    assert not any(evidence[k] in str(latest) for k in ("digest", "event", "device"))
    assert record(old["phone_reply"]["review"]).status_code == 400
    assert not call("list").json().get("pending")
    assert call("read", **evidence).status_code == 400
    drafts.assignment.no_dispatch(inbox[0])
    record(latest["phone_reply"]["review"]).raise_for_status()
    assert call("receipt", **evidence).status_code == 400


def test_receipt_must_match_assignment_bytes_ticket_and_unchanged_source(inbox, monkeypatch):
    call, detail, _, evidence = released(inbox, monkeypatch)
    for change in ({"digest": "8"*64}, {"revision": "9"*64}, {"device": "d"*64},
                   {"event": str(uuid4())}, {"body": "其他文字"}, {"digest": []}):
        for action in ("probe", "receipt"):
            assert call(action, **{**evidence, **change}).status_code == 400
    assert call("probe", **evidence).json()["state"] == "pending"
    _, _, listing, client, route, scope, _ = inbox
    original = next(r for r in listing() if r["phone"] == 1)
    client.post(route, params=scope, json={"action": "withdraw", "id": original["id"]}).raise_for_status()
    assert call("receipt", **evidence).status_code == 400
    assert not call("list").json().get("pending")
    assert not detail()["phone_reply"]["assigned"].get("displayed")


def test_returning_to_same_topic_cannot_reuse_the_previous_screen_receipt(inbox, monkeypatch):
    store, _, _, client, _, scope, _ = inbox
    call, detail, _, evidence = released(inbox, monkeypatch)
    other = store.workspace.create("切换后的主题", business=scope["business_id"])
    for selected in (other, scope):
        client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    assert call("probe", **evidence).status_code == 400
    assert call("receipt", **evidence).status_code == 400
    assert not call("list").json().get("pending")
    assert detail()["state"] == "phone_assigned"


def test_expired_display_is_not_proof_of_absence(inbox, monkeypatch):
    from plugins.operations import phone_reply_drafts

    call, detail, _, evidence = released(inbox, monkeypatch)
    assert call("probe", **evidence).json()["state"] == "pending"
    later = phone_reply_drafts.now() + 121
    monkeypatch.setattr(phone_reply_drafts, "now", lambda: later)
    assert call("receipt", **evidence).status_code == 400
    assert not call("list").json().get("pending")
    assert detail()["state"] == "phone_assigned"
    drafts.assignment.no_dispatch(inbox[0])

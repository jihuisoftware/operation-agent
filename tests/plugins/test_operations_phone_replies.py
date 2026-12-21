"""A phone reply is a human report against one existing web notification."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from plugins.operations import message_review, messages, phone_control
from tests.plugins import test_operations_shared_inbox as shared
from tests.plugins.test_operations_phone_control import request as control_request

inbox = shared.inbox


def linked(inbox):
    store, send, _, client, route, scope, _ = inbox
    shared.web(store)
    ref = send()
    ident = ref["message"]

    def detail():
        reply = client.get(route.removesuffix("phone-observations") + ident, params=scope)
        reply.raise_for_status()
        return reply.json()

    def record(review, **extra):
        return client.post(route, params=scope, json=dict(action="record_reply", message=ident, review=review, **extra))

    return ident, detail, record


def approve(store, ident, monkeypatch):
    monkeypatch.setattr("plugins.operations.workflow.generate", lambda *a: {
        "actions": ["reply"], "reply": "未发送的网页方案", "reason": "答复"})
    for op in ("generate", "approve"):
        message_review.decide(store, ident, {"operation": op, "revision": messages.detail(store, ident)["revision"]})


def test_two_phones_share_one_operator_decision_and_no_reply_command(inbox, monkeypatch):
    store, send, listing, client, route, scope, _ = inbox
    ident, detail, record = linked(inbox)
    send(device="e" * 64, event=str(uuid4()))
    approve(store, ident, monkeypatch)
    row = detail()
    offer = row["phone_reply"]
    assert offer["post"] == shared.POST and offer["comment"] == shared.COMMENT
    assert record(offer["review"], reply="不要保存或发送此内容").status_code == 400
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(record, [offer["review"]] * 2))
    assert sorted(r.status_code for r in answers) == [200, 400]
    assert next(r.json() for r in answers if r.status_code == 200) == {"state": "handled", "message": ident}
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"operation": "execute", "revision": row["revision"]})
    shared.web(store)
    assert [item["reply_state"] for item in listing()] == ["phone", "phone"]
    for ref in listing():
        client.post(route, params=scope, json={"action": "withdraw", "id": ref["id"]}).raise_for_status()
    saved = detail()
    assert saved["state"] == "handled" and saved["flow_state"] == "done"
    assert "phone_reply" not in saved and not saved["receipt"] and not saved["reply"]
    assert [h["event"] for h in saved["history"]].count("phone_reply") == 1
    assert shared.DEVICE not in str(saved)
    assert not messages.pending(store, shared.ACCOUNT, "reply", auto=True)
    assert store.claim("viewer") is None
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()


def test_queued_command_cannot_be_superseded_by_an_older_phone_confirmation(inbox, monkeypatch):
    store = inbox[0]
    ident, detail, record = linked(inbox)
    approve(store, ident, monkeypatch)
    row = detail()
    message_review.decide(store, ident, {"operation": "execute", "revision": row["revision"]})
    assert record(row["phone_reply"]["review"]).status_code == 400
    latest = detail()
    assert latest["state"] == "review_queued" and "phone_reply" not in latest


def test_changed_mobile_sources_require_a_fresh_review(inbox):
    _, send, listing, client, route, scope, _ = inbox
    _, detail, record = linked(inbox)
    review = detail()["phone_reply"]["review"]
    send(device="e" * 64, event=str(uuid4()))
    assert record(review).status_code == 400
    refreshed = detail()["phone_reply"]["review"]
    for item in listing():
        client.post(route, params=scope, json={"action": "withdraw", "id": item["id"]}).raise_for_status()
    assert record(refreshed).status_code == 400
    assert "phone_reply" not in detail()


@pytest.mark.parametrize("change", ["topic", "edited"])
def test_changed_phone_review_cannot_close_a_notification(inbox, change):
    store, _, _, client, _, scope, _ = inbox
    _, detail, record = linked(inbox)
    review = detail()["phone_reply"]["review"]
    if change == "topic":
        other = store.workspace.create("临时主题", business=scope["business_id"])
        for selected in (other, scope):
            client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    else:
        item = dict(id=shared.COMMENT, comment_id=shared.COMMENT, note_id=shared.POST, text="评论修改", sender_id="reader")
        messages.read_items(store, "reply", shared.ACCOUNT, shared._normalize("reply", [item]), auto=False, day="2026-12-19")
    assert record(review).status_code == 400
    latest = detail()
    assert latest["state"] != "handled" and latest["phone_reply"]["review"] != review


@pytest.mark.parametrize("interruption", ["unconfirmed", "takeover"])
def test_phone_report_cannot_replace_required_platform_verification(inbox, monkeypatch, interruption):
    store, _, listing, *_ = inbox
    ident, detail, record = linked(inbox)
    approve(store, ident, monkeypatch)
    row = detail()
    if interruption == "unconfirmed":
        message_review.decide(store, ident, {"operation": "execute", "revision": row["revision"]})
        command = store.claim("viewer")
        store.acknowledge(command["id"], "viewer", {"state": "unknown"})
    else:
        hold = control_request(store)
        assert phone_control.control(store.workspace, hold)["state"] == "held"
        phone_control.control(store.workspace, {"id": hold["id"], "action": "release"})
        shared.login_status.observe(store, {"platform": "xiaohongshu", "account_id": shared.ACCOUNT,
                                           "state": "logged_in", "worker": "viewer"})
    assert record(row["phone_reply"]["review"]).status_code == 400
    assert "phone_reply" not in detail()
    assert detail()["flow_state"] == "verify"
    assert listing()[0]["reply_state"] == "check"


def test_mismatched_or_unnumbered_shares_never_offer_a_phone_decision(inbox):
    store, send, listing, *_ = inbox
    shared.web(store)
    send(comment="")
    send(post="b" * 24, event=str(uuid4()))
    row, = messages.listing(store)["items"]
    assert "phone_reply" not in messages.detail(store, row["id"])
    assert all("reply_state" not in item for item in listing())

"""Only the assigned phone can receive one approved public reply for display."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from plugins.operations import message_review, messages
from tests.plugins import test_operations_phone_assignment as assignment
from tests.plugins import test_operations_phone_replies as replies
from tests.plugins import test_operations_shared_inbox as shared

inbox = shared.inbox
TEXT = "未发送的网页方案"


def select(inbox, monkeypatch, *, approve=True):
    store, send, _, client, _, scope, body = inbox
    ident, detail, record = replies.linked(inbox)
    send(device="d" * 64, event=str(uuid4()))
    if approve:
        replies.approve(store, ident, monkeypatch)
    first = detail()["phone_reply"]["choices"][0]
    assignment.request(inbox, ident, first["review"]).raise_for_status()

    def call(action, **fields):
        return client.post("/api/plugins/operations/workspaces/phone-draft", params=scope, json={
            "account": body["account"], "epoch": body["epoch"], "action": "reply_" + action, **fields})
    return call, detail, record


def fields(call):
    card, = call("list").json()["items"]
    assert card["phone"] == 1 and card["comment"] == shared.COMMENT
    assert TEXT not in str(card) and shared.DEVICE not in str(card)
    return dict(id=card["id"], revision=card["revision"], device=shared.DEVICE, event=str(uuid4()))


def test_only_original_phone_once_even_on_lost_read_and_no_premature_web_return(inbox, monkeypatch):
    call, detail, record = select(inbox, monkeypatch)
    data = fields(call)
    assert call("prepare", **dict(data, device="d" * 64)).status_code == 400
    ready = call("prepare", **data).json()
    assert TEXT not in str(ready)
    data["review"] = ready["review"]
    assert call("read", **dict(data, event=str(uuid4()))).status_code == 400
    before = detail()["phone_reply"]["assigned"]["review"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call("read", **data), range(2)))
    assert sorted(r.status_code for r in results) == [200, 400]
    sent = next(r.json() for r in results if r.status_code == 200)
    assert sent == {"title": ready["title"], "body": TEXT}
    assert ready["bytes"] == len((sent["title"] + "\n" + TEXT).encode())
    assert not call("list").json()["items"]
    assert call("prepare", **{**fields_before_read(data), "event": str(uuid4())}).status_code == 400
    latest = detail()
    assigned = latest["phone_reply"]["assigned"]
    assert assigned["previewed"] and not assigned["can_return"]
    for review in (before, assigned["review"]):
        assert assignment.request(inbox, latest["id"], review, "return_reply").status_code == 400
    assert record(latest["phone_reply"]["review"]).json()["state"] == "handled"
    assignment.no_dispatch(inbox[0])


def fields_before_read(data):
    return {key: value for key, value in data.items() if key != "review"}


def test_after_preview_a_fresh_check_is_required_to_return_and_old_text_stays_consumed(inbox, monkeypatch):
    from plugins.operations import phone_reply_drafts

    call, detail, _ = select(inbox, monkeypatch)
    assert detail()["phone_reply"]["assigned"]["preview_available"]
    data = fields(call)
    token = call("prepare", **data).json()["review"]
    call("read", **data, review=token).raise_for_status()
    old = detail()
    early = old["phone_reply"]["assigned"]["review"]
    later = phone_reply_drafts.now() + 121
    monkeypatch.setattr(phone_reply_drafts, "now", lambda: later)
    assert assignment.request(inbox, old["id"], early, "return_reply").status_code == 400
    fresh = detail()["phone_reply"]["assigned"]
    assert fresh["can_return"]
    assignment.request(inbox, old["id"], fresh["review"], "return_reply").raise_for_status()
    new = detail()["phone_reply"]["choices"][0]
    assignment.request(inbox, old["id"], new["review"]).raise_for_status()
    assert not call("list").json()["items"]
    assert call("read", **data, review=token).status_code == 400
    assignment.no_dispatch(inbox[0])


@pytest.mark.parametrize("change", ["withdraw", "edit", "policy", "return", "completed"])
def test_recheck_blocks_changed_reply_before_releasing_text(inbox, monkeypatch, change):
    store, _, listing, client, route, scope, _ = inbox
    call, detail, record = select(inbox, monkeypatch)
    data = fields(call)
    data["review"] = call("prepare", **data).json()["review"]
    row = detail()
    if change == "withdraw":
        ref = next(r for r in listing() if r["phone"] == 1)
        client.post(route, params=scope, json={"action":"withdraw", "id":ref["id"]}).raise_for_status()
    elif change == "edit":
        item = dict(id=shared.COMMENT, comment_id=shared.COMMENT, note_id=shared.POST, sender_id="reader", text="原文已修改")
        messages.read_items(store, "reply", shared.ACCOUNT, shared._normalize("reply", [item]), auto=False, day="2026-12-19")
    elif change == "policy":
        version, policy = store.policy()
        policy["allowed"]["reply"] = False
        store.configure(policy, version)
    else:
        result = (record(row["phone_reply"]["review"]) if change == "completed" else
                  assignment.request(inbox, row["id"], row["phone_reply"]["assigned"]["review"], "return_reply"))
        result.raise_for_status()
    assert call("read", **data).status_code == 400
    assert not call("list").json()["items"]


def test_unapproved_reply_and_sensitive_text_cannot_be_displayed(inbox, monkeypatch):
    store = inbox[0]
    call, detail, _ = select(inbox, monkeypatch, approve=False)
    assert not call("list").json()["items"]
    row = detail()
    assignment.request(inbox, row["id"], row["phone_reply"]["assigned"]["review"], "return_reply").raise_for_status()
    monkeypatch.setattr("plugins.operations.workflow.generate", lambda *a: {
        "actions":["reply"], "reply":"请核对验证码 123456", "reason":"样例"})
    for op in ("generate", "approve"):
        message_review.decide(store, row["id"], {"operation":op,"revision":detail()["revision"]})
    choice = detail()["phone_reply"]["choices"][0]
    assignment.request(inbox, row["id"], choice["review"]).raise_for_status()
    assert not call("list").json()["items"]

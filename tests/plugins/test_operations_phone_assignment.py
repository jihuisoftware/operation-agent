"""One explicit phone owner or a web command can win for a shared comment."""
from concurrent.futures import ThreadPoolExecutor
import json
from uuid import uuid4
from zipfile import ZipFile

import pytest

from plugins.operations import message_review, messages, operator_digest, operator_memory
from plugins.operations.execution import principals
from plugins.operations.policy import local_day
from tests.plugins import test_operations_phone_replies as replies
from tests.plugins import test_operations_shared_inbox as shared
from tests.plugins.test_operations_portable_effects import transfer

inbox = shared.inbox


def request(inbox, message, review, action="assign_reply"):
    _, _, _, client, route, scope, _ = inbox
    return client.post(route, params=scope, json=dict(message=message, action=action, review=review))


def no_dispatch(store):
    version, policy = store.policy()
    message_review.prepare_notifications(store, policy, local_day(policy), version)
    message_review.execute_approved_notifications(store, policy, local_day(policy), version)
    assert store.claim("viewer") is None
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()


def test_concurrent_phone_handoff_survives_withdrawal_and_only_one_human_result(inbox, monkeypatch):
    store, send, listing, client, route, scope, _ = inbox
    ident, detail, record = replies.linked(inbox)
    send(device="d" * 64, event=str(uuid4()))
    replies.approve(store, ident, monkeypatch)
    old = detail()
    offer = old["phone_reply"]
    choices = offer["choices"]
    assert [c["phone"] for c in choices] == [1, 2]
    assert request(inbox, ident, offer["review"]).status_code == 400
    assert record(choices[0]["review"]).status_code == 400
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda c: request(inbox, ident, c["review"]), choices))
    assert sorted(r.status_code for r in results) == [200, 400]
    winner = choices[next(i for i, response in enumerate(results) if response.status_code == 200)]
    held = detail()
    assert held["flow_state"] == "tracking" and held["state"] == "phone_assigned"
    assert held["phone_reply"]["assigned"]["phone"] == winner["phone"]
    assert all(row["reply_phone"] == winner["phone"] for row in listing())
    assert messages.listing(store, state="flow_tracking")["total"] == 1
    assert "choices" not in held["phone_reply"] and not held.get("proposal")
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"operation": "execute", "revision": old["revision"]})
    for item in listing():
        client.post(route, params=scope, json={"action": "withdraw", "id": item["id"]}).raise_for_status()
    shared.web(store)
    no_dispatch(store.workspace.store())
    assert record(held["phone_reply"]["review"]).status_code == 400
    refreshed = detail()["phone_reply"]
    assert refreshed["assigned"]["phone"] == winner["phone"]
    assert record(refreshed["review"]).json()["state"] == "handled"
    assert request(inbox, ident, refreshed["assigned"]["review"], "return_reply").status_code == 400
    no_dispatch(store)


def test_return_requires_no_reply_confirmation_and_discards_prior_approval(inbox, monkeypatch):
    store = inbox[0]
    ident, detail, record = replies.linked(inbox)
    replies.approve(store, ident, monkeypatch)
    offer = detail()["phone_reply"]
    choice, = offer["choices"]
    assert request(inbox, ident, choice["review"]).json()["state"] == "phone_assigned"
    fresh = detail()["phone_reply"]
    assert request(inbox, ident, fresh["review"], "return_reply").status_code == 400
    release = fresh["assigned"]["review"]
    assert request(inbox, ident, release, "return_reply").json()["state"] == "phone_returned"
    assert request(inbox, ident, release, "return_reply").status_code == 400
    assert record(fresh["review"]).status_code == 400
    assert request(inbox, ident, choice["review"]).status_code == 400
    no_dispatch(store)
    row = detail()
    assert row["flow_state"] == "generate" and not row.get("proposal")
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"operation": "execute", "revision": row["revision"]})
    message_review.decide(store, ident, {"operation": "generate", "revision": row["revision"]})
    assert detail()["flow_state"] == "review"
    no_dispatch(store)


@pytest.mark.parametrize("outcome", ["assigned", "returned", "reported", "completed"])
def test_same_account_and_business_transfer_keep_only_live_phone_reply_fences(inbox, tmp_path, outcome):
    store = inbox[0]
    ident, detail, record = replies.linked(inbox)
    if outcome != "reported":
        choice, = detail()["phone_reply"]["choices"]
        request(inbox, ident, choice["review"]).raise_for_status()
    offer = detail()["phone_reply"]
    if outcome == "returned":
        request(inbox, ident, offer["assigned"]["review"], "return_reply").raise_for_status()
    elif outcome in ("completed", "reported"):
        record(offer["review"]).raise_for_status()
    payload = dict(account_id=shared.ACCOUNT, target=shared.COMMENT, proposal={"actions": ["reply"]})
    with store.connection() as db:
        pending = operator_digest.pending_messages(db, store.scope)
        assert bool(pending) == (outcome in ("assigned", "returned"))
        if pending:
            assert pending[0]["id"] == ident and "手机" in pending[0]["detail"]
        principals.check(db, "other-slot", {**payload, "account_id": "other"})
        if outcome == "returned":
            principals.check(db, "other-slot", payload)
        else:
            with pytest.raises(ValueError, match="其他账号位置"):
                principals.check(db, "other-slot", payload)
    target, archive = transfer(tmp_path, store)
    with ZipFile(archive) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
    assert "可以介绍一下吗" not in json.dumps(manifest, ensure_ascii=False)
    assert shared.DEVICE not in str(manifest)
    effects = [item for item in manifest["topics"][0]["effects"] if item["operation"] == "reply"]
    if outcome == "returned":
        assert not effects
        return
    effect, = effects
    assert effect["state"] == ("pending" if outcome == "assigned" else "applied")
    assert effect["reference"] == ident[:16]
    restored = target.store(store.scope["business_id"], store.scope["id"])
    with restored.connection() as db, pytest.raises(ValueError, match="迁移"):
        principals.check(db, "other-slot", payload)


def test_previously_authorized_answer_still_needs_approval_after_return(inbox):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    question = detail()["text"]
    answer = "新款可以在笔记里查看。"
    operator_memory.author(store, {"epoch": store.scope["run_epoch"], "category": "行业知识",
                                   "question": question, "statement": answer})
    item = dict(id=shared.COMMENT, comment_id=shared.COMMENT, note_id=shared.POST, sender_id="reader",
                content=question, text=question)
    messages.read_items(store, "reply", shared.ACCOUNT, shared._normalize("reply", [item]), auto=False, day="2026-12-19")
    message_review.decide(store, ident, {"operation": "generate", "revision": detail()["revision"]})
    approved = detail()
    assert approved["flow_state"] == "execute"
    choice, = approved["phone_reply"]["choices"]
    request(inbox, ident, choice["review"]).raise_for_status()
    release = detail()["phone_reply"]["assigned"]["review"]
    request(inbox, ident, release, "return_reply").raise_for_status()
    message_review.decide(store, ident, {"operation": "generate", "revision": detail()["revision"]})
    generated = detail()
    assert generated["flow_state"] == "review" and generated["proposal"]["reply"] == answer
    no_dispatch(store)


def test_phone_and_web_race_cannot_both_obtain_the_comment(inbox, monkeypatch):
    store = inbox[0]
    ident, detail, _ = replies.linked(inbox)
    replies.approve(store, ident, monkeypatch)
    row = detail()
    choice, = row["phone_reply"]["choices"]

    def execute():
        try:
            message_review.decide(store, ident, {"operation": "execute", "revision": row["revision"]})
        except messages.Conflict:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        web = pool.submit(execute)
        phone = pool.submit(request, inbox, ident, choice["review"])
    assigned = phone.result().status_code == 200
    assert assigned != web.result()
    assert detail()["state"] == ("phone_assigned" if assigned else "review_queued")
    assert bool(store.claim("viewer")) == web.result()

"""Only a matching, explicitly requested web observation may close the phone assignment."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from plugins.operations import message_review, messages
from plugins.operations.execution import principals
from tests.plugins import test_operations_phone_reply_receipts as receipts
from tests.plugins.test_operations_portable_effects import transfer

inbox = receipts.inbox


def ready(inbox, monkeypatch):
    store, _, _, client, route, scope, _ = inbox
    call, detail, record, evidence = receipts.released(inbox, monkeypatch)
    assert "web_check" not in detail()["phone_reply"]["assigned"]
    call("receipt", **evidence).raise_for_status()
    ident = detail()["id"]

    def queue(review):
        return client.post(route, params=scope, json=dict(action="verify_reply", message=ident, review=review))

    return store, detail, queue, record


def begin(store, detail, queue):
    offer = detail()["phone_reply"]["assigned"]["web_check"]
    queue(offer["review"]).raise_for_status()
    command = store.claim("viewer")
    assert command["kind"] == "message_review" and command["payload"]["verify_only"] is True
    assert command["payload"]["proposal"]["actions"] == ["reply"]
    assert "write_attempt" not in command
    assert message_review.check_execution(store, command["id"], "viewer")["ok"]
    with pytest.raises(messages.Conflict):
        message_review.check_execution(store, command["id"], "viewer", submitting=True)
    return command


def match(command):
    return dict(state="confirmed", phone_match=command["id"], submitted=False)


def test_read_only_match_closes_assignment_without_writes_or_charges(inbox, monkeypatch):
    store, detail, queue, record = ready(inbox, monkeypatch)
    old = detail()
    command = begin(store, detail, queue)
    assert detail()["phone_reply"]["assigned"]["web_check"] == {"state":"checking"}
    assert record(old["phone_reply"]["review"]).status_code == 400
    assert queue(old["phone_reply"]["assigned"]["web_check"]["review"]).status_code == 400
    store.acknowledge(command["id"], "viewer", match(command))
    final = detail()
    assert final["state"] == "handled" and final["flow_state"] == "done"
    assert final["history"][-1]["event"] == "phone_reply_verified"
    assert "phone_reply" not in final and not final["can_retry"]
    assert all(r["reply_state"] == "verified" for r in inbox[2]())
    assert store.claim("viewer") is None
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()


@pytest.mark.parametrize("receipt", [
    {"state":"unknown"}, {"state":"failed","not_applied":["reply"]},
    {"state":"confirmed","verified":{"reply":"旧执行器"}}, {"state":"confirmed","phone_match":"stale"},
])
def test_inconclusive_evidence_can_only_request_a_new_read(inbox, monkeypatch, receipt):
    store, detail, queue, _ = ready(inbox, monkeypatch)
    old = detail()["phone_reply"]["assigned"]["web_check"]["review"]
    command = begin(store, detail, queue)
    store.acknowledge(command["id"], "viewer", receipt)
    row = detail()
    assert row["state"] == "phone_assigned" and row["phone_reply"]["assigned"]["web_check"]["state"] == "unknown"
    assert queue(old).status_code == 400
    for operation in ("execute", "retry_review"):
        with pytest.raises(messages.Conflict):
            message_review.decide(store, row["id"], dict(operation=operation, revision=row["revision"]))
    assert store.claim("viewer") is None
    assert begin(store, detail, queue)["id"] != command["id"]


def test_verified_phone_reply_remains_protected_on_another_computer(inbox, monkeypatch, tmp_path):
    store, detail, queue, _ = ready(inbox, monkeypatch)
    command = begin(store, detail, queue)
    store.acknowledge(command["id"], "viewer", match(command))
    directory, _ = transfer(tmp_path, store)
    restored = directory.store(store.scope["business_id"], store.scope["id"])
    with restored.connection() as db:
        effects = db.execute("SELECT operation,state FROM directory.transfer_effects").fetchall()
        assert [tuple(row) for row in effects] == [("reply", "applied")]
        with pytest.raises(ValueError, match="迁移"):
            principals.check(db, "other", command["payload"])


def test_leaving_the_topic_before_claim_cannot_expose_the_old_reply_to_the_worker(inbox, monkeypatch):
    store, detail, queue, _ = ready(inbox, monkeypatch)
    _, _, _, client, _, scope, _ = inbox
    queue(detail()["phone_reply"]["assigned"]["web_check"]["review"]).raise_for_status()
    other = store.workspace.create("等待核验时切换", business=scope["business_id"])
    for selected in (other, scope):
        client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    assert store.claim("viewer") is None
    assert detail()["state"] == "phone_assigned"
    assert "web_check" not in detail()["phone_reply"]["assigned"]


def test_concurrent_checks_and_source_withdrawal_fence_late_success(inbox, monkeypatch):
    store, detail, queue, _ = ready(inbox, monkeypatch)
    _, _, listing, client, route, scope, _ = inbox
    review = detail()["phone_reply"]["assigned"]["web_check"]["review"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(r.status_code for r in pool.map(queue, [review,review])) == [200,400]
    command = store.claim("viewer")
    assert store.claim("peer") is None
    original = next(r for r in listing() if r["phone"] == 1)
    client.post(route, params=scope, json=dict(action="withdraw", id=original["id"])).raise_for_status()
    with pytest.raises(messages.Conflict):
        message_review.check_execution(store, command["id"], "viewer")
    store.acknowledge(command["id"], "viewer", match(command))
    assert detail()["state"] == "phone_assigned"
    assert "web_check" not in detail()["phone_reply"]["assigned"]
    assert store.claim("viewer") is None

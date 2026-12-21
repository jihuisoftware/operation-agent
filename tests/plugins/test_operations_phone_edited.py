"""Match an operator-entered public reply without uploading it or authorizing a write."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import time
from uuid import uuid4

import pytest

from plugins.operations import message_review, messages
from tests.plugins import test_operations_phone_assignment as assignment
from tests.plugins import test_operations_phone_reply_checks as checks
from tests.plugins import test_operations_phone_replies as replies

inbox = replies.inbox
TEXT = "周六十点到店就可以啦"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def proof():
    event = str(uuid4())
    return dict(event=event, reply_digest=digest(digest(event) + "\n" + TEXT))


@pytest.mark.parametrize("previewed", [True, False])
def test_confirm_only_on_assigned_phone_and_do_not_keep_actual_text(inbox, monkeypatch, previewed):
    store, send, listing, *_ = inbox
    if previewed:
        _, detail, _, _ = checks.ready(inbox, monkeypatch)
    else:
        ident, detail, _ = replies.linked(inbox)
        assignment.request(inbox, ident, detail()["phone_reply"]["choices"][0]["review"]).raise_for_status()
    fields = proof()
    send(code=400, action="reply_review", **fields, device="d"*64)
    review = send(action="reply_review", **fields)
    assert store.claim("viewer") is None
    fields.update(check=review["check"])
    assert send(action="receipt", **fields)["state"] == "unknown"
    send(code=400, **fields, text=TEXT)
    send(code=400, **dict(fields,reply_digest="3"*64))
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda _: send(**fields), range(2)))
    assert rows[0] == rows[1] == send(action="receipt", **fields)
    assert rows[0]["state"] == "accepted" and rows[0]["phone"] == 1
    assert detail()["phone_reply"]["assigned"]["web_check"]["state"] == "checking"
    command = store.claim("viewer")
    assert command["payload"]["verify_only"] and "write_attempt" not in command
    assert command["payload"]["proposal"]["reply"] == ""
    assert command["payload"]["edited"] == {"salt":digest(fields["event"]), "digest":fields["reply_digest"]}
    assert TEXT not in str(command) and fields["event"] not in str(command)
    with pytest.raises(messages.Conflict):
        message_review.check_execution(store, command["id"], "viewer", submitting=True)
    store.acknowledge(command["id"], "viewer", dict(state="confirmed", submitted=False, edited_match=command["id"]))
    final = detail()
    assert final["state"] == "handled" and not final["reply"]
    assert TEXT not in str(final) and fields["reply_digest"] not in str(final)
    assert send(action="receipt", **fields) == rows[0]
    assert listing()[0]["reply_state"] == "verified"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()


@pytest.mark.parametrize("edited", [False, True])
def test_lost_phone_check_keeps_assignment_until_an_explicit_new_read(inbox, monkeypatch, edited):
    from plugins.operations import workspace_broker
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    store, detail, queue, _ = checks.ready(inbox, monkeypatch)
    _, send, *_ = inbox
    fields = proof()
    before = detail()["phone_reply"]["assigned"]
    if edited:
        fields["check"] = send(action="reply_review", **fields)["check"]
        send(**fields)
    else:
        queue(before["web_check"]["review"]).raise_for_status()
    old = store.claim("viewer")
    assert old["payload"]["verify_only"] is True
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)

    def poll():
        return workspace_broker.poll(store.workspace, store.scope["account"], "replacement", False,
                                     read_protocol=2, write_protocol=1)["command"]

    assert poll() is None
    current = detail()
    assert current["state"] == "phone_assigned" and not current.get("can_retry")
    assert "断开" in current["reason"]
    assigned = current["phone_reply"]["assigned"]
    assert assigned["phone"] == before["phone"]
    check = assigned["web_check"]
    assert check["state"] == "unknown" and check["disconnected"] is True
    assert bool(check.get("edited")) == edited
    assert TEXT not in str(current) and fields["reply_digest"] not in str(current)
    if edited:
        assert send(**fields) == send(action="receipt", **fields)
    assert queue(before["web_check"]["review"]).status_code == 400
    assert poll() is None
    queue(check["review"]).raise_for_status()
    new = poll()
    assert new["id"] != old["id"] and new["payload"]["verify_only"] and "write_attempt" not in new
    assert new["payload"].get("edited") == old["payload"].get("edited")
    field = "edited_match" if edited else "phone_match"
    with pytest.raises(ValueError):
        store.acknowledge(old["id"], "viewer", {"state": "confirmed", "submitted": False, field: old["id"]})
    assert detail()["state"] == "phone_assigned"
    store.acknowledge(new["id"], "replacement", {"state": "confirmed", "submitted": False, field: new["id"]})
    assert detail()["state"] == "handled"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()


def test_legacy_match_cannot_close_a_different_reply_or_trigger_resend(inbox, monkeypatch):
    store, detail, queue, _ = checks.ready(inbox, monkeypatch)
    _, send, *_ = inbox
    fields = proof()
    check = send(action="reply_review", **fields)["check"]
    send(**fields, check=check)
    command = store.claim("viewer")
    store.acknowledge(command["id"], "viewer", checks.match(command))
    check = detail()["phone_reply"]["assigned"]["web_check"]
    assert check["state"] == "unknown" and check["edited"]
    assert "正在核对" not in detail()["reason"]
    assert store.claim("viewer") is None
    queue(check["review"]).raise_for_status()
    again = store.claim("viewer")
    assert again["payload"]["edited"] == command["payload"]["edited"]
    assert again["payload"]["verify_only"] is True


def test_switching_topics_while_disconnected_requires_new_phone_evidence(inbox, monkeypatch):
    from plugins.operations import workspace_broker
    from plugins.operations.worker_heartbeat import HEARTBEAT_SECONDS

    store, detail, _, _ = checks.ready(inbox, monkeypatch)
    _, send, _, client, _, scope, _ = inbox
    fields = proof()
    fields["check"] = send(action="reply_review", **fields)["check"]
    assert send(**fields)["state"] == "accepted"
    command = store.claim("viewer")
    other = store.workspace.create("切换后重连", business=scope["business_id"])
    for selected in (other, scope):
        client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    now = time.time() + HEARTBEAT_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: now)
    result = workspace_broker.poll(store.workspace, store.scope["account"], "replacement", False, read_protocol=2)
    assert result["command"] is None
    assert store.command(command["id"])["state"] == "done"
    send(code=400, **fields)
    current = detail()
    assert current["state"] == "phone_assigned"
    assert "web_check" not in current["phone_reply"]["assigned"]
    assert "接手手机" in current["reason"] and "正在核对" not in current["reason"]
    assert store.claim("replacement") is None


def test_stale_or_unlinked_share_cannot_queue_a_web_check(inbox, monkeypatch):
    store, send, listing, client, route, scope, _ = inbox
    fields = proof()
    send(code=400, action="reply_review", **fields)
    assert listing() == []
    checks.ready(inbox, monkeypatch)
    check = send(action="reply_review", **fields)["check"]
    origin = next(item for item in listing() if item["phone"] == 1)
    client.post(route, params=scope, json=dict(action="withdraw", id=origin["id"])).raise_for_status()
    send(code=400, **fields, check=check)
    assert store.claim("viewer") is None

"""A reviewed reply is never a send grant. Bind a single send and any later check to its original."""
import pytest
from fastapi import HTTPException

from plugins.operations import message_review, messages, runtime, workflow
from plugins.operations.dashboard import message_api
from tests.plugins.operations_support import record_agent_requests
from tests.plugins.test_operations_inbox_drafts import detail, setup_drafting
from tests.plugins.test_operations_scheduled_inboxes import observe, worker
from tests.plugins.test_operations_write_attempts import poll


def prepare(tmp_path, monkeypatch, site="douyin"):
    store, now, _ = setup_drafting(tmp_path, monkeypatch, {site})
    record_agent_requests(monkeypatch, lambda _: {"reply": "周末开放。"})
    execute = worker([])

    def native(owner, kind, payload):
        result = execute(owner, kind, payload)
        if payload["platform"] == site:
            result["groups"]["reply"][0].update(native="same", comment="读者留言", tab="")
        return result

    monkeypatch.setattr(workflow, "browser", native)
    runtime.tick(store, now, scheduled=True)
    row = detail(site)
    message_api.update(row["id"], dict(operation="site_review", revision=row["revision"],
                                       review=row["site_reply"]["review"], text="周六开放。"))
    approved = detail(site)
    assert approved["site_reply"]["can_send"]
    return store, approved


def send(row):
    return message_api.update(row["id"], dict(operation="site_send", revision=row["revision"],
                                               review=row["site_reply"]["review"], confirmed=True))


def claim(store):
    return poll(store, site_reply_protocol=1, web_protocol=1)["command"]


def permit(store, command):
    return message_review.check_execution(store, command["id"], "web", True,
                                          write_attempt=command.get("write_attempt"), step="reply")


def proof():
    return dict(state="confirmed", verified={"reply": "原评论已确认"},
                evidence=dict(native="same", author="123", reply_id="response-1", text="周六开放。"))


def test_explicit_approval_negotiation_and_one_grant(tmp_path, monkeypatch):
    store, row = prepare(tmp_path, monkeypatch)
    assert not claim(store)
    send(row)
    with pytest.raises(HTTPException):
        send(row)
    assert not poll(store, web_protocol=1)["command"]
    assert not store.claim("old", web_protocol=1)
    command = claim(store)
    assert command["intent"] == "site.reply" and command["payload"]["platform"] == "douyin"
    assert command["payload"]["proposal"]["reply"] == "周六开放。"
    assert permit(store, command)["permit"]["operation"] == "reply"
    with pytest.raises(ValueError):
        permit(store, command)
    store.acknowledge(command["id"], "web", proof(), write_attempt=command["write_attempt"])
    final = detail("douyin")
    assert final["state"] == "handled" and final["reply"] == "周六开放。"
    assert final["site_delivery"]["state"] == "confirmed"
    with store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


def test_unconfirmed_send_only_allows_readback(tmp_path, monkeypatch):
    store, row = prepare(tmp_path, monkeypatch)
    send(row)
    command = claim(store)
    permit(store, command)
    report = proof()
    report["evidence"]["author"] = "other"
    store.acknowledge(command["id"], "web", report, write_attempt=command["write_attempt"])
    assert store.command(command["id"])["result"]["state"] == "unknown"
    with store.connection() as db:
        assert db.execute("SELECT outcome FROM write_receipts WHERE attempt=?",
                          (command["write_attempt"]["id"],)).fetchone()[0] == "unknown"
    pending = detail("douyin")
    assert pending["site_delivery"]["state"] == "unknown"
    with pytest.raises(HTTPException):
        send(row)
    message_api.update(row["id"], dict(operation="site_verify", revision=pending["revision"]))
    check = claim(store)
    assert check["intent"] == "site.verify" and not check.get("write_attempt")
    with pytest.raises(ValueError):
        permit(store, check)
    store.acknowledge(check["id"], "web", proof())
    assert detail("douyin")["site_delivery"]["state"] == "confirmed"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1


@pytest.mark.parametrize("change", ["account", "content", "selection"])
def test_change_after_claim_fences_click(tmp_path, monkeypatch, change):
    from plugins.operations.dashboard.workspace_api import save_pull_platforms

    store, row = prepare(tmp_path, monkeypatch)
    send(row)
    command = claim(store)
    if change == "account":
        observe(store, "douyin", "new")
        observe(store, "douyin")
    elif change == "content":
        items = [{"id": row["target"], "text": "原评论更新", "comment": "换了文字"}]
        messages.read_items(store, "reply", "123", items, auto=False, day="2026-12-29",
                            platform="douyin", site_version=store.policy()[0])
    else:
        save_pull_platforms({"platforms": []})
    with pytest.raises(ValueError):
        permit(store, command)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_only_a_cancelled_unclaimed_request_can_be_released(tmp_path, monkeypatch):
    store, row = prepare(tmp_path, monkeypatch)
    send(row)
    pending = detail("douyin")
    with pytest.raises(HTTPException):
        message_api.update(row["id"], dict(operation="site_release", revision=pending["revision"]))
    version, policy = store.policy()
    store.configure({**policy, "allowed": {**policy["allowed"], "reply": False}}, version)
    cancelled = detail("douyin")
    assert cancelled["site_delivery"]["state"] == "cancelled"
    message_api.update(row["id"], dict(operation="site_release", revision=cancelled["revision"]))
    assert not detail("douyin")["site_reply"].get("can_send")
    assert not claim(store)


def test_positive_worker_result_without_a_permit_never_settles_as_sent(tmp_path, monkeypatch):
    store, row = prepare(tmp_path, monkeypatch)
    send(row)
    command = claim(store)
    store.acknowledge(command["id"], "web", proof(), write_attempt=command["write_attempt"])
    recorded = detail("douyin")
    assert not recorded["reply"]
    assert recorded["site_delivery"]["state"] == "unknown"
    assert store.command(command["id"])["result"]["state"] == "unknown"
    with pytest.raises(HTTPException):
        message_api.update(row["id"], dict(operation="site_release", revision=recorded["revision"]))

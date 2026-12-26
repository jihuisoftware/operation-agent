"""Negotiated public comments retain evidence across a missing final acknowledgement."""
import base64
import json
import time
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest

from plugins.operations import action_details, browser_evidence, evidence_storage, review_queue, service
from plugins.operations.execution.quality import report
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action
from tests.plugins.test_operations_principal_ledger import setup
from tests.plugins.test_operations_write_attempts import grant, poll

NOTE = "a" * 24
BASELINE = {"target": "note:" + NOTE, "ids": ["old"]}
PROOF = {"state": "confirmed", "note_id": NOTE, "comment_id": "new-1", "account_id": "me",
         "url": "https://www.xiaohongshu.com/search_result/" + NOTE + "?xsec_token=private",
         "evidence": "new own comment"}


@pytest.fixture
def claimed(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces())
    identity = store.reserve_action(action(target=BASELINE["target"]), 1)
    command = poll(store)["command"]
    assert command["intent"] == "comment.create"
    return store, identity, command


def ack(store, command, proof):
    store.acknowledge(command["id"], "web", deepcopy(proof), write_attempt=command["write_attempt"])


def record(store, command, phase, **fields):
    return browser_evidence.record_step(store, command["id"], "web", {
        "name": "verify_interaction", "sequence": 6, "phase": phase,
        "write_attempt": command["write_attempt"], **fields,
    })


def test_unarmed_comment_cannot_report_confirmation(claimed):
    store, _, command = claimed
    with pytest.raises(ValueError, match="许可"):
        ack(store, command, PROOF)
    assert store.command(command["id"])["state"] == "running"


@pytest.mark.parametrize("armed", [False, True])
def test_comment_control_failure_is_local_to_the_note_even_after_restart(claimed, armed):
    from plugins.operations.action_admission import ActionDeferred

    store, identity, command = claimed
    if armed:
        grant(store, command, comment_baseline=BASELINE)
    # The durable permit overrides an outdated client's pre-submit verdict.
    ack(store, command, {"state": "blocked", "error_code": "COMMENT_LAYOUT_CHANGED",
                         "error": "评论入口已变化", "dispatch_state": "read_only", "submitted": False})
    store = Workspaces().store()
    assert not store.blocked("comment", 1)
    detail = action_details.detail(store, identity)
    assert not detail["comment_hold"]
    assert detail["state"] == ("unknown" if armed else "blocked")
    store.manual_run_id = "debug:next"
    if armed:
        with pytest.raises(ActionDeferred):
            store.reserve_action(action(target=BASELINE["target"]), 1)
    assert store.reserve_action(action(target="note:another"), 1)
    fresh = poll(store)["command"]
    if armed:
        assert fresh["kind"] == "verify" and "write_attempt" not in fresh
        store.acknowledge(fresh["id"], "web", {"state": "unknown"})
        fresh = poll(store)["command"]
    assert fresh["payload"]["target"] == "note:another"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(armed)


@pytest.mark.parametrize("armed", [False, True])
def test_unlinked_legacy_hold_requires_separate_recovery(claimed, armed):
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    store, identity, command = claimed
    if armed:
        grant(store, command, comment_baseline=BASELINE)
    ack(store, command, {"state": "unknown" if armed else "blocked", "submitted": armed})
    store.put("block", {"action_id": identity, "version": 1, "kind": "comment",
                        "error_code": "COMMENT_LAYOUT_CHANGED"})
    store = Workspaces().store()
    assert store.blocked("comment", 1) and not store.blocked("publish", 1)
    with pytest.raises(ValueError, match="暂停"):
        store.reserve_action(action(target="note:" + "c" * 24), 1)
    with store.connection() as db:
        state = dict(db.execute("SELECT id,state FROM actions"))
        assert state[identity] == ("unknown" if armed else "blocked")
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(armed)
    url = f"/api/plugins/operations/actions/{identity}"
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    with TestClient(web_server.app) as client:
        resume = url + "/resume-comments"
        assert client.post(resume, params=params, json={}).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def hold():
            return client.get(url + "/detail", params=params).json()["comment_hold"]

        if armed:
            assert hold() == {"pending": True, "review": None}
            assert client.post(resume, params=params, json={"review": None}).status_code == 400
            check = client.post(url + "/check", params=params).json()
            assert store.command(check["command_id"])["kind"] == "verify"
            assert hold()["pending"]
            service.resolve_action(store, identity, "confirmed", "原帖确认已有评论")
        old = hold()
        assert old["review"] and not old["pending"]
        policy = store.policy()[1]
        policy["limits"]["comment"] += 1
        version = store.configure(policy, 1)
        assert store.blocked("comment", version)
        assert client.post(resume, params=params, json={"review": old["review"]}).status_code == 400
        body = {"review": hold()["review"]}
        assert client.post(resume, params=params, json=body).status_code == 200
        assert client.post(resume, params=params, json=body).status_code == 400
        assert not hold()
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='interact'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(armed)
        assert db.execute("SELECT count(*) FROM events WHERE kind='capability_recovered'").fetchone()[0] == 1
    with pytest.raises(ValueError):
        grant(store, command, comment_baseline=BASELINE)
    assert store.reserve_action(action(target="note:" + "d" * 24), version)
    fresh = poll(store)["command"]
    assert fresh["id"] != command["id"] and fresh["intent"] == "comment.create"
    grant(store, fresh, comment_baseline={"target": fresh["payload"]["target"], "ids": []})


def test_queued_comment_does_not_dispatch_under_a_layout_hold(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces())
    queued = store.reserve_action(action(target=BASELINE["target"]), 1)
    store.put("block", {"kind": "comment", "version": 1, "error_code": "COMMENT_LAYOUT_CHANGED"})
    assert not poll(store)["command"]
    assert action_details.detail(store, queued)["state"] == "blocked"


def test_layout_hold_also_blocks_a_comment_already_claimed_before_the_hold(claimed):
    store, _, command = claimed
    store.put("block", {"kind": "comment", "version": 1, "error_code": "COMMENT_LAYOUT_CHANGED"})
    with pytest.raises(ValueError, match="暂停"):
        grant(store, command, comment_baseline=BASELINE)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("changes", [
    {"target": "note:other"}, {"ids": ["old", "old"]}, {"ids": [""]}, {"ids": [True]},
    {"ids": [str(i) for i in range(201)]}, {"text": "not an identifier"},
])
def test_baseline_must_be_bounded_and_belong_to_this_post(claimed, changes):
    store, _, command = claimed
    with pytest.raises(ValueError):
        grant(store, command, comment_baseline={**BASELINE, **changes})
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("changes", [
    {"comment_id": "old"}, {"comment_id": "bad?token"}, {"comment_id": None}, {"note_id": "b" * 24},
    {"account_id": "other"}, {"url": "https://example.org/explore/" + NOTE}, {"state": "published"},
])
def test_mismatched_or_preexisting_comment_is_not_a_receipt(claimed, changes):
    store, _, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    with pytest.raises(ValueError):
        ack(store, command, {**PROOF, **changes})
    assert store.command(command["id"])["state"] == "running"


@pytest.mark.parametrize("lost", ["unknown", "submitted", "expired"])
def test_late_comment_is_attributed_without_releasing_new_owner_or_replaying_click(claimed, lost):
    store, identity, command = claimed
    permit = grant(store, command, comment_baseline=BASELINE)
    assert permit["comment_bound"] is True
    if lost == "expired":
        with store.connection() as db:
            db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
        assert store.command(command["id"])["state"] == "unknown"
    else:
        ack(store, command, {"state": lost, "submitted": True})
    with store.workspace.connection() as db:
        db.execute("INSERT OR REPLACE INTO account_leases VALUES (?,?,?,?,?)",
                   (store.scope["account"], store.scope["id"], "other", "newer", time.time() + 30))
    fresh = Workspaces().store()
    for _ in range(2):
        ack(fresh, command, PROOF)
    saved = fresh.command(command["id"])["result"]
    assert saved["late_receipt"] and saved["state"] == "confirmed"
    assert saved["comment_id"] == "new-1" and "private" not in json.dumps(saved)
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='comment'").fetchone()[0] == 1
        assert db.execute("SELECT command_id FROM directory.account_leases").fetchone()[0] == "newer"
        assert not db.execute("SELECT 1 FROM commands WHERE kind='verify' AND state='queued'").fetchone()
    detail = action_details.detail(fresh, identity)
    assert detail["state"] == "confirmed" and detail["snapshot"] is None
    assert "迟到" in detail["issue"]["title"] and "new-1" in detail["issue"]["help"]
    assert report(fresh)["groups"][0]["late"] == 1


@pytest.mark.parametrize("delivery", ["expire", "interruption", "late_step"])
def test_completed_step_is_sufficient_when_the_final_ack_is_lost(claimed, delivery):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    record(store, command, "started")
    if delivery == "late_step":
        ack(store, command, {"state": "unknown"})
    stored = record(store, command, "completed", result=PROOF)
    assert "write_attempt" not in stored and "private" not in str(stored)
    if delivery == "expire":
        with store.connection() as db:
            db.execute("UPDATE commands SET expires=0 WHERE id=?", (command["id"],))
    if delivery == "interruption":
        store.acknowledge(command["id"], "web", {"state": "unknown", "submitted": True,
                          "dispatch_state": "submission_started", "error_code": "SYSTEM_SUSPENDED"}, interruption=True)
    fresh = Workspaces().store()
    assert fresh.command(command["id"])["result"]["comment_id"] == PROOF["comment_id"]
    assert fresh.command(command["id"])["result"]["late_receipt"]
    assert action_details.detail(fresh, identity)["state"] == "confirmed"
    with ZipFile(BytesIO(base64.b64decode(evidence_storage.diagnostic(fresh, identity)["data"]))) as archive:
        exported = archive.read("diagnostic.json")
        assert json.loads(exported)["action"]["result"]["comment_id"] == "new-1"
        assert b"private" not in exported and command["write_attempt"]["id"].encode() not in exported
    ack(fresh, command, PROOF)
    with fresh.connection() as db:
        assert not db.execute("SELECT 1 FROM commands WHERE state IN ('running','queued')").fetchone()
        assert db.execute("SELECT count(*) FROM write_receipts WHERE outcome='confirmed'").fetchone()[0] == 1


@pytest.mark.parametrize("invalid", ["wrong type", {**PROOF, "url": "https://www.xiaohongshu.com:9000/explore/" + NOTE}])
def test_step_checks_original_url_before_evidence_redaction(claimed, invalid):
    store, _, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    record(store, command, "started")
    with pytest.raises(ValueError):
        record(store, command, "completed", result=invalid)
    ack(store, command, {"state": "unknown"})
    assert store.command(command["id"])["result"]["state"] == "unknown"


def test_late_confirmation_does_not_overwrite_a_human_or_an_unrelated_attempt(claimed):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    ack(store, command, {"state": "unknown"})
    service.resolve_action(store, identity, "failed", "operator decision")
    with pytest.raises(ValueError):
        ack(store, command, PROOF)
    assert action_details.detail(store, identity)["state"] == "failed"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_receipts WHERE outcome='confirmed'").fetchone()


def test_legacy_unstructured_late_comment_cannot_resolve_an_unknown_result(claimed):
    store, identity, command = claimed
    grant(store, command)
    ack(store, command, {"state": "unknown"})
    with pytest.raises(ValueError):
        ack(store, command, {"state": "confirmed", "evidence": "unbound"})
    assert store.command(command["id"])["result"]["state"] == "unknown"
    assert action_details.detail(store, identity)["can_check_comment"] is False
    with pytest.raises(ValueError, match="人工核对"):
        review_queue.request_check(store, identity)


def check_after_disconnect(store, command):
    grant(store, command, comment_baseline=BASELINE)
    ack(store, command, {"state": "unknown", "submitted": True})
    check = poll(store)["command"]
    assert check["kind"] == "verify" and "write_attempt" not in check
    assert check["payload"]["comment_baseline"] == BASELINE
    return check


@pytest.mark.parametrize("readback", [False, True])
def test_account_and_text_confirm_without_comment_number(claimed, readback):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    record(store, command, "started")
    match = {**PROOF, "matched_text": command["payload"]["text"]}
    del match["comment_id"]
    if readback:
        ack(store, command, {"state": "unknown", "submitted": True})
        check = poll(store)["command"]
        assert check["kind"] == "verify" and check["payload"]["comment_baseline"]["after_submit"]
        with pytest.raises(ValueError):
            store.acknowledge(check["id"], "web", {**match, "matched_text": "不同内容"})
        store.acknowledge(check["id"], "web", match)
    else:
        with pytest.raises(ValueError):
            ack(store, command, {**match, "account_id": "other"})
        record(store, command, "completed", result=match)
        ack(store, command, match)
    detail = action_details.detail(Workspaces().store(), identity)
    assert detail["state"] == "confirmed" and detail["issue"]["kind"] == "resolved"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands WHERE state IN ('running','queued')").fetchone()


def test_old_number_is_evidence_to_wait_never_a_new_receipt(claimed):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    record(store, command, "started")
    ack(store, command, {"state": "unknown", "submitted": True})
    check = poll(store)["command"]
    assert check["kind"] == "verify" and check["payload"]["comment_baseline"]["after_submit"]
    prior = dict(account_id="me", note_id=NOTE, comment_id="old")
    old = dict(state="unknown", preexisting_comment=prior)
    for invalid in (dict(prior, comment_id="new"), dict(prior, note_id="another"),
                    dict(prior, account_id="other"), dict(prior, text="irrelevant")):
        with pytest.raises(ValueError):
            store.acknowledge(check["id"], "web", dict(old, preexisting_comment=invalid))
    with pytest.raises(ValueError):
        store.acknowledge(check["id"], "web", dict(PROOF, matched_text=command["payload"]["text"],
                                                   preexisting_comment=prior))
    store.acknowledge(check["id"], "web", old)
    fresh = Workspaces().store()
    detail = action_details.detail(fresh, identity)
    assert detail["state"] == "unknown" and detail["can_check_comment"]
    assert "发送前" in detail["issue"]["help"] and "old" in detail["issue"]["help"]
    assert detail["tracking"]["state"] == "needs_attention"
    review_queue.request_check(fresh, identity)
    again = poll(fresh)["command"]
    assert again["kind"] == "verify" and "write_attempt" not in again
    fresh.acknowledge(again["id"], "web", dict(PROOF, matched_text=command["payload"]["text"]))
    settled = action_details.detail(fresh, identity)
    assert settled["state"] == "confirmed" and not settled["tracking"].get("preexisting_id")
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM commands WHERE kind='interact'").fetchone()[0] == 1


@pytest.mark.parametrize("lost", ["ack", "step"])
def test_old_number_blocks_weak_followup_across_restart_without_replaying(claimed, lost):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    record(store, command, "started")
    prior = dict(account_id="me", note_id=NOTE, comment_id="old")
    first = dict(state="unknown", preexisting_comment=prior)
    if lost == "ack":
        record(store, command, "failed", result=first)
        ack(store, command, dict(state="unknown", submitted=True))
    else:
        ack(store, command, first)
    fresh = Workspaces().store()
    check = poll(fresh)["command"]
    assert check["kind"] == "verify" and check["payload"]["comment_baseline"]["preexisting_id"] == "old"
    weak = {**PROOF, "matched_text": command["payload"]["text"]}
    del weak["comment_id"]
    fresh.acknowledge(check["id"], "web", weak)
    detail = action_details.detail(fresh, identity)
    assert detail["state"] == "unknown" and detail["tracking"]["reason"] == "preexisting_comment"
    assert "old" in detail["issue"]["help"]
    with pytest.raises(ValueError):
        ack(fresh, command, weak)
    ack(fresh, command, PROOF)
    settled = action_details.detail(fresh, identity)
    assert settled["state"] == "confirmed" and settled["tracking"]["reason"] == "confirmed"
    assert not settled["tracking"].get("preexisting_id")


def test_read_only_comment_match_stays_pending_until_human_or_original_receipt(claimed):
    store, identity, command = claimed
    check = check_after_disconnect(store, command)
    candidate = {"state": "unknown", "comment_candidate": {k: PROOF[k] for k in ("account_id", "comment_id", "note_id")}}
    store.acknowledge(check["id"], "web", candidate)
    fresh = Workspaces().store()
    detail = action_details.detail(fresh, identity)
    assert detail["can_check_comment"] and detail["state"] == "unknown"
    assert detail["tracking"]["state"] == "needs_attention" and "new-1" in detail["issue"]["help"]
    assert fresh.reserve_action(action(target=BASELINE["target"]), 1) is None
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands WHERE state IN ('running','queued')").fetchone()
    ack(fresh, command, PROOF)
    assert action_details.detail(fresh, identity)["state"] == "confirmed"


@pytest.mark.parametrize("bad", [PROOF, {"state": "published"}, {"state": "unknown", "comment_candidate": {
    "account_id": "me", "comment_id": "old", "note_id": NOTE}}])
def test_independent_review_cannot_supply_a_write_receipt(claimed, bad):
    store, identity, command = claimed
    check = check_after_disconnect(store, command)
    with pytest.raises(ValueError):
        store.acknowledge(check["id"], "web", bad)
    assert action_details.detail(store, identity)["state"] == "unknown"
    store.acknowledge(check["id"], "web", {"state": "unknown"})
    assert action_details.detail(store, identity)["tracking"]["state"] == "needs_attention"
    new = review_queue.request_check(store, identity)["command_id"]
    assert new != check["id"]
    assert store.command(new)["kind"] == "verify"


@pytest.mark.parametrize("delivery", ["two_acks", "step_then_ack", "ack_then_step", "two_steps", "late_acks"])
def test_different_receipts_for_one_comment_require_a_human(claimed, delivery):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    other = {**PROOF, "comment_id": "new-2"}
    if "step" in delivery:
        record(store, command, "started")
    if delivery == "late_acks":
        ack(store, command, {"state": "unknown"})
    if delivery in ("step_then_ack", "two_steps"):
        record(store, command, "completed", result=PROOF)
    else:
        ack(store, command, PROOF)
    if delivery in ("ack_then_step", "two_steps"):
        record(store, command, "completed", result=other)
    else:
        ack(store, command, other)
    fresh = Workspaces().store()
    for result in (PROOF, other, {"state": "unknown"}):
        ack(fresh, command, result)
    detail = action_details.detail(fresh, identity)
    assert not detail["can_check_comment"] and detail["state"] == "unknown"
    assert detail["tracking"]["state"] == "needs_attention"
    assert all(text in detail["issue"]["help"] for text in ("new-1", "new-2"))
    assert "冲突" in detail["issue"]["title"]
    with pytest.raises(ValueError, match="人工核对"):
        review_queue.request_check(fresh, identity)
    with pytest.raises(ValueError, match="未知结果先核对"):
        service.retry_action(fresh, identity)
    with fresh.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM directory.principal_leases").fetchone()
        assert not db.execute("SELECT 1 FROM commands WHERE state IN ('running','queued')").fetchone()
        assert db.execute("SELECT state FROM directory.account_actions WHERE action_id=?", (identity,)).fetchone()[0] == "unknown"
    service.resolve_action(fresh, identity, "confirmed", "原帖核对为 new-1")
    ack(fresh, command, other)
    resolved = action_details.detail(fresh, identity)
    assert resolved["state"] == "confirmed" and resolved["tracking"]["state"] == "manual"
    previous = resolved["manual_history"][0]["previous_result"]
    assert previous["evidence_conflict"] == ["new-1", "new-2"] and "private" not in str(previous)


def test_unrelated_or_unauthenticated_comment_cannot_dispute_a_valid_result(claimed):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    ack(store, command, PROOF)
    with pytest.raises(ValueError):
        ack(store, command, {**PROOF, "comment_id": "old"})
    with pytest.raises(ValueError):
        ack(store, {**command, "write_attempt": {}}, {**PROOF, "comment_id": "other"})
    assert action_details.detail(store, identity)["state"] == "confirmed"


def test_dispute_does_not_clear_a_different_lease_or_duplicate_receipt_history(claimed):
    store, identity, command = claimed
    grant(store, command, comment_baseline=BASELINE)
    ack(store, command, PROOF)
    with store.workspace.connection() as db:
        db.execute("INSERT INTO account_leases VALUES (?,?,?,?,?)",
                   (store.scope["account"], store.scope["id"], "other", "newer", time.time() + 30))
    for _ in range(2):
        ack(store, command, {**PROOF, "comment_id": "second"})
    with store.connection() as db:
        assert db.execute("SELECT command_id FROM directory.account_leases").fetchone()[0] == "newer"
        assert db.execute("SELECT count(*) FROM comment_conflicts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_receipts WHERE outcome='unknown'").fetchone()[0] == 1
    assert not action_details.detail(store, identity)["can_retry"]

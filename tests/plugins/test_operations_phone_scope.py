"""One phone handover fences every observed slot of the same platform principal."""
import json
import time
import uuid

import pytest

from plugins.operations import phone_control, web_control, workspace_broker
from plugins.operations.business_run import permit_submit
from plugins.operations.workspace_execution import link_account, observe_account
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action
from tests.plugins.test_operations_phone_control import request
from tests.plugins.test_operations_principal_ledger import login, setup, switch_slot


def slots(tmp_path, principal="me"):
    directory = Workspaces(tmp_path)
    first = setup(directory)
    second = switch_slot(directory, principal)
    return directory, first.scope["account"], second


def release(directory, body):
    return phone_control.control(directory, {"action": "release", "id": body["id"]})["state"]


def test_pause_follows_actual_principal_across_slots_and_drains_both_leases(tmp_path):
    directory, alias, active = slots(tmp_path)
    body = request(active)
    with directory.connection() as db:
        db.execute("INSERT INTO account_leases VALUES (?,?,?,?,?)",
                   (alias, "old-topic", "window-a", "pending", time.time() + 90))
        db.execute("INSERT INTO read_endpoints VALUES (?,?,?,?,?,?,?,?)",
                   ("old", alias, "window-a", "business", 1, 3, 1, time.time()))
    assert phone_control.control(directory, body)["state"] == "waiting"
    reopened = Workspaces(tmp_path)
    assert release(reopened, body) == "waiting"
    reply = workspace_broker.poll(reopened, alias, "window-a", False, takeover=False)
    assert reply["takeover"] == {"held": True, "owned": False, "phone": True}
    assert not reply["command"] and body["id"] not in json.dumps(reply)
    with reopened.connection() as db:
        assert tuple(db.execute("SELECT generation,ready FROM read_endpoints WHERE id='old'").fetchone()) == (4, 0)
        assert web_control.account_state(db, alias, "", cleanup=False)["phone"]
        db.execute("DELETE FROM account_leases WHERE command_id='pending'")
    assert release(reopened, body) == "released"
    assert not workspace_broker.poll(reopened, alias, "window-a", False)["takeover"]["held"]


def test_return_to_old_slot_cannot_reuse_pre_takeover_login_or_queued_write(tmp_path):
    directory, alias, active = slots(tmp_path)
    body = request(active)
    assert phone_control.control(directory, body)["state"] == "held"
    assert release(directory, body) == "released"
    scope = active.scope
    link_account(directory, scope["business_id"], alias)
    store = Workspaces(tmp_path).store(scope["business_id"], scope["id"])
    prior = {"run_epoch": scope["run_epoch"], "account_id": "me"}
    with store.connection() as db:
        assert phone_control.stale(store, db, prior)
        new = phone_control.stamp(store, db, prior)
        assert new["phone_revision"] > 0
        db.execute("INSERT INTO commands VALUES ('new',NULL,'publish',?,'running','web',?,'{}')",
                   (json.dumps(new), time.time() + 60))
        with pytest.raises(ValueError, match="登录"):
            permit_submit(store, db, "new", "web", scope["run_epoch"])
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()
        observe_account(store, {"worker": "web", "platform": "xiaohongshu", "state": "logged_in", "account_id": "me"}, db)
        with pytest.raises(ValueError, match="终端"):
            permit_submit(store, db, "new", "web", scope["run_epoch"])
        db.execute("UPDATE commands SET state='cancelled' WHERE id='new'")
    assert store.reserve_action(action(), store.policy()[0])
    fresh = store.claim("web")["id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, fresh, "web", store.scope["run_epoch"])


def test_switching_accounts_during_hold_does_not_unprotect_the_original_identity(tmp_path):
    directory, alias, active = slots(tmp_path)
    body = request(active)
    phone_control.control(directory, body)
    login(active, "different")
    with directory.connection() as db:
        assert phone_control.held(db, alias, "")
    assert release(directory, body) == "released"
    next_hold = request(active)
    assert phone_control.control(directory, next_hold)["state"] == "held"
    with directory.connection() as db:
        assert not phone_control.held(db, alias, "")
    assert release(directory, body) == "released"
    assert phone_control.control(directory, {"id": next_hold["id"], "action": "status"})["state"] == "held"


def test_platform_is_part_of_identity_and_unknown_or_nickname_does_not_create_a_hold(tmp_path):
    directory, alias, active = slots(tmp_path, "different")
    login(active, "me", "zhihu")
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id,identity) VALUES ('nickname','different')")
    body = request(active)
    assert phone_control.control(directory, body)["state"] == "held"
    with directory.connection() as db:
        for slot in (alias, "nickname"):
            assert not phone_control.held(db, slot, "")
    login(active, "me", "xiaohongshu")
    with directory.connection() as db:
        assert phone_control.held(db, alias, "")
        assert not phone_control.held(db, "nickname", "")


def test_an_existing_web_hold_on_the_other_slot_wins_without_new_phone_authority(tmp_path):
    directory, alias, active = slots(tmp_path)
    with directory.connection() as db:
        web_control.account_takeover(db, alias, "operator", True, prefix="")
    assert phone_control.control(directory, request(active))["state"] == "occupied"
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM phone_controls").fetchone()


def test_preexisting_active_hold_survives_upgrade_without_inventing_history(tmp_path):
    directory, alias, active = slots(tmp_path)
    with directory.connection() as db:
        # Simulate a topic reopened with the previous public phone-control schema.
        db.execute("INSERT INTO phone_controls(id,account,epoch,started) VALUES (?,?,?,?)",
                   (str(uuid.uuid4()), active.scope["account"], active.scope["run_epoch"], time.time()))
        db.executescript("DROP TABLE IF EXISTS phone_control_slots; DROP TABLE IF EXISTS phone_control_subjects;")
    with Workspaces(tmp_path).connection() as db:
        assert phone_control.held(db, alias, "")


def test_after_relink_the_alias_needs_a_new_login_before_reservation_or_charge(tmp_path):
    from tests.plugins.test_operations_write_attempts import grant, poll
    directory, alias, active = slots(tmp_path)
    body = request(active)
    assert phone_control.control(directory, body)["state"] == "held"
    assert release(directory, body) == "released"
    login(active)
    link_account(directory, active.scope["business_id"], alias)
    fresh = directory.store(active.scope["business_id"], active.scope["id"])
    version = fresh.policy()[0]
    with pytest.raises(ValueError, match="重新检查"):
        fresh.reserve_action(action(), version)
    with fresh.connection() as db:
        for table in ("actions", "commands", "directory.charges", "directory.account_claims"):
            assert not db.execute("SELECT 1 FROM " + table).fetchone()
    login(fresh)
    assert fresh.reserve_action(action(), version)
    command = poll(fresh)["command"]
    assert grant(fresh, command)["operation"] == "comment.create"


def test_a_separate_platform_login_cannot_admit_an_approved_notification(tmp_path, monkeypatch):
    from tests.plugins.test_operations_message_review import prepare, decide
    directory = Workspaces(tmp_path)
    store, notification = prepare(tmp_path, monkeypatch, "reply", ["like"], store=directory.store())
    login(store)
    body = request(store)
    phone_control.control(directory, body)
    assert release(directory, body) == "released"
    login(store, platform="zhihu")
    decide(store, notification, "generate")
    decide(store, notification, "approve")
    with pytest.raises(ValueError, match="重新检查"):
        decide(store, notification, "execute")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges").fetchone()
    login(store)
    decide(store, notification, "execute")
    assert store.claim("web")["kind"] == "message_review"


def test_independent_account_is_not_fenced_after_release(tmp_path):
    directory, other, active = slots(tmp_path, "unrelated")
    body = request(active)
    phone_control.control(directory, body)
    assert release(directory, body) == "released"
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM phone_control_slots WHERE slot=?", (other,)).fetchone()
        assert not db.execute("SELECT 1 FROM phone_control_subjects").fetchone()


def test_takeover_between_notification_steps_keeps_prior_proof_and_never_auto_replays(tmp_path, monkeypatch):
    from plugins.operations import message_review, messages
    from tests.plugins.test_operations_message_review import prepare, decide
    from tests.plugins.test_operations_write_attempts import poll

    directory = Workspaces(tmp_path)
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=directory.store())
    login(store)
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    command = poll(store)["command"]
    attempt = command["write_attempt"]
    message_review.check_execution(store, command["id"], "web", submitting=True, write_attempt=attempt, step="like")
    assert poll(store, "other")["write_owner"]["message_id"] == ident
    body = request(store)
    assert phone_control.control(directory, body)["state"] == "waiting"
    assert "write_owner" not in poll(store, "other")
    with pytest.raises(ValueError, match="手机"):
        message_review.check_execution(store, command["id"], "web", submitting=True, write_attempt=attempt, step="reply")
    assert release(directory, body) == "waiting"
    outcome = {"state": "blocked", "verified": {"like": "核对到点赞"}, "submitted": False}
    store.acknowledge(command["id"], "web", outcome, write_attempt=attempt)
    assert messages.detail(store, ident)["review_steps"] == {"like": "confirmed", "reply": "pending"}
    assert release(directory, body) == "released"
    reopened = Workspaces(tmp_path).store()
    login(reopened)
    assert not poll(reopened)["command"]
    assert messages.detail(reopened, ident)["state"] == "review_verify"
    with pytest.raises(messages.Conflict):
        decide(reopened, ident, "retry_review")
    decide(reopened, ident, "verify_review")
    check = poll(reopened)["command"]
    assert check["payload"]["verify_only"] and check["payload"]["previously_verified"] == {"like": "核对到点赞"}
    assert "write_attempt" not in check
    with reopened.connection() as db:
        assert [row[0] for row in db.execute("SELECT operation FROM write_permits")] == ["like"]
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == 1


def test_new_hold_cannot_be_ended_by_replaying_an_old_release(tmp_path):
    directory, alias, active = slots(tmp_path)
    first, second = request(active), request(active)
    assert phone_control.control(directory, first)["state"] == "held"
    assert release(directory, first) == "released"
    assert phone_control.control(directory, second)["state"] == "held"
    assert release(directory, first) == "released"
    with directory.connection() as db:
        assert phone_control.held(db, alias, "")
    assert release(directory, second) == "released"

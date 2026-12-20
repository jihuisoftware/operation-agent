"""A live command alone cannot grant a write after an operator or a login change."""
import pytest

from plugins.operations import execution_pause, login_status, readiness, workspace_broker
from plugins.operations.business_run import permit_submit
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action
from tests.plugins.test_operations_principal_ledger import login, setup
from tests.plugins import test_operations_write_attempts as writes

queued = writes.topic


def claim(store, negotiated):
    protocols = {"read_protocol": 2, "write_protocol": 1} if negotiated else {}
    command = workspace_broker.poll(store.workspace, store.scope["account"], "web", False, **protocols)["command"]
    assert ("write_attempt" in command) is negotiated
    return command


def permit(store, command):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return permit_submit(store, db, command["id"], "web", store.scope["run_epoch"],
                             write_attempt=command.get("write_attempt"))


def denied(store, command):
    with pytest.raises(ValueError):
        permit(store, command)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM operator.submissions WHERE command=?", (command["id"],)).fetchone()
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("change", ["paused", "blocked", "web_hold", "lease_replaced", "principal_released"])
def test_legacy_comment_rechecks_live_authority_just_before_submission(tmp_path, change):
    store = setup(Workspaces(tmp_path))
    assert store.reserve_action(action(), 1)
    command = claim(store, False)
    if change == "paused":
        version, policy = store.policy()
        store.configure({**policy, "paused": True}, version)
    if change == "blocked":
        with store.connection() as db:
            execution_pause.set_block(store, db, {"error_code": "ACCOUNT_CHANGED"})
    if change == "web_hold":
        readiness.takeover(store, "viewer", True)
    if change == "lease_replaced":
        with store.workspace.connection() as db:
            db.execute("UPDATE account_leases SET command_id='replacement'")
    if change == "principal_released":
        with store.workspace.connection() as db:
            db.execute("DELETE FROM principal_leases")
    denied(store, command)


@pytest.mark.parametrize("negotiated", [False, True])
@pytest.mark.parametrize("change", ["logout", "different", "web_hold"])
def test_roundtrip_to_the_same_login_does_not_rearm_an_old_publication(queued, negotiated, change):
    store = queued
    command = claim(store, negotiated)
    if change == "web_hold":
        readiness.takeover(store, "viewer", True)
        readiness.takeover(store, "viewer", False)
    else:
        if change == "logout":
            login_status.observe(store, {"platform": "xiaohongshu", "worker": "web", "state": "logged_out"})
        else:
            login(store, "other")
        login(store)
    reopened = Workspaces(store.workspace.root).store()
    denied(reopened, command)
    with reopened.connection() as db:
        assert db.execute("SELECT command_id FROM directory.principal_leases").fetchone()[0] == command["id"]


@pytest.mark.parametrize("negotiated", [False, True])
def test_repeat_observation_of_the_same_principal_keeps_a_valid_claim(queued, negotiated):
    command = claim(queued, negotiated)
    login(queued)
    login(queued, "unrelated", platform="zhihu")
    grant = permit(queued, command)
    assert bool(grant) is negotiated


def test_legacy_permit_cannot_be_replayed_or_marked_unsubmitted_after_a_lost_reply(queued):
    command = claim(queued, False)
    assert permit(queued, command) is None
    reopened = Workspaces(queued.workspace.root).store()
    with pytest.raises(ValueError, match="核对"):
        permit(reopened, command)
    failure = {"state": "failed", "submitted": False, "dispatch_state": "not_started", "error": "回执丢失"}
    for _ in range(2):
        reopened.acknowledge(command["id"], "web", failure.copy())
    receipt = reopened.command(command["id"])["result"]
    assert receipt["state"] == "unknown" and receipt["submitted"] is True
    assert receipt["dispatch_state"] == "submission_started"
    proof = {"state": "published", "evidence": "已核对原作品", "note_id": "a" * 24,
             "url": "https://www.xiaohongshu.com/explore/" + "a" * 24, "account_id": "me",
             "publication": {"execution": "verified", "platform": "published", "content": "matched"}}
    reopened.acknowledge(command["id"], "web", proof)
    with reopened.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "published"
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 1


def test_legacy_double_click_and_a_lost_ack_cannot_reopen_a_comment(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    store = setup(Workspaces(tmp_path))
    store.reserve_action(action(), 1)
    command = claim(store, False)

    def submit(_):
        try:
            permit(store, command)
        except ValueError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(submit, range(2))) == [False, True]
    store.acknowledge(command["id"], "web", {"state": "blocked", "submitted": False})
    assert store.command(command["id"])["result"]["state"] == "unknown"
    assert not store.reserve_action(action(), 1)


def test_legacy_review_allows_only_the_remaining_number_of_approved_steps(tmp_path, monkeypatch):
    from plugins.operations import message_review, messages
    from tests.plugins.test_operations_message_review import decide, prepare

    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=Workspaces(tmp_path).store())
    login(store)
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    command = claim(store, False)

    def check(**fields):
        return message_review.check_execution(store, command["id"], "web", **fields)

    with pytest.raises(ValueError):
        check(submitting=True, step="like")
    for _ in range(2):
        assert check(submitting=False) == {"ok": True}
        assert check(submitting=True) == {"ok": True}
    with pytest.raises(ValueError, match="核对"):
        check(submitting=True)
    store.acknowledge(command["id"], "web", {"state": "blocked", "submitted": False, "verified": {"like": "已赞"}})
    assert messages.detail(store, ident)["state"] == "review_verify"
    assert not messages.detail(store, ident)["can_retry"]
    decide(store, ident, "verify_review")
    verify = store.claim("web")
    assert verify["payload"]["previously_verified"] == {"like": "已赞"}
    assert verify["payload"]["verify_only"]


@pytest.mark.parametrize("negotiated", [False, True])
def test_held_notification_does_not_requeue_when_the_old_worker_reports_no_click(tmp_path, monkeypatch, negotiated):
    from plugins.operations import messages
    from tests.plugins.test_operations_message_review import decide, prepare
    from tests.plugins.test_operations_notification_handover import tick

    store, ident = prepare(tmp_path, monkeypatch, "reply", ["reply"], store=Workspaces(tmp_path).store())
    login(store)
    for op in ("generate", "approve", "execute"):
        decide(store, ident, op)
    command = claim(store, negotiated)
    readiness.takeover(store, "operator", True)
    readiness.takeover(store, "operator", False)
    store.acknowledge(command["id"], "web", {"state": "failed", "submitted": False},
                      write_attempt=command.get("write_attempt"))
    assert tick(store) == "没有可执行的已通过通知"
    view = messages.detail(store, ident)
    assert view["state"] == "review_verify" and not view["can_retry"]
    decide(store, ident, "verify_review")
    assert store.claim("web")["payload"]["verify_only"]


@pytest.mark.parametrize("negotiated", [False, True])
def test_login_change_after_permission_still_accepts_receipt_and_releases_only_its_lease(queued, negotiated):
    command = claim(queued, negotiated)
    permit(queued, command)
    login(queued, "another")
    login(queued)
    with pytest.raises(ValueError):
        permit(queued, command)
    queued.acknowledge(command["id"], "web", {
        "state": "published", "evidence": "原账号发布记录", "account_id": "me", "note_id": "a" * 24,
        "url": "https://www.xiaohongshu.com/explore/" + "a" * 24,
        "publication": {"execution": "verified", "platform": "published", "content": "matched"},
    }, write_attempt=command.get("write_attempt"))
    with queued.connection() as db:
        assert db.execute("SELECT state FROM actions").fetchone()[0] == "published"
        assert not db.execute("SELECT 1 FROM directory.invalid_write_leases").fetchone()
        assert not db.execute("SELECT 1 FROM directory.principal_leases").fetchone()

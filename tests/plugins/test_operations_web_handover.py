"""A manual browser session can handle notifications before the next worker heartbeat."""
import pytest

from plugins.operations import message_review, messages, readiness
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_notification_handover as handover
from tests.plugins.test_operations_message_review import decide
from tests.plugins.test_operations_notification_quality import groups, summary

approved = handover.approved


def manual(store, expired=False):
    assert readiness.takeover(store, "operator", True) == {"held": True}
    if expired:
        with store.workspace.connection() as db:
            db.execute("UPDATE account_holds SET seen=0 WHERE worker='operator'")
    else:
        assert readiness.takeover(store, "operator", False) == {"held": False}


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize("expired", [False, True])
def test_web_handover_detaches_old_approvals_even_if_the_window_disappears(approved, queued, expired):
    store, key = approved
    if queued:
        decide(store, key, "execute")
    original = messages.detail(store, key)
    manual(store, expired)
    reopened = Workspaces(store.workspace.root).store()
    assert handover.tick(reopened) == "没有可执行的已通过通知"
    assert not reopened.claim("web")
    view = messages.detail(reopened, key)
    assert view["state"] == "review_verify" and view["web_recheck"] and not view["can_retry"]
    assert view["revision"] != original["revision"] and "网页" in view["reason"]
    assert messages.listing(reopened, state="flow_verify", account_view=True)["total"] == 1
    for op in ("retry_review", "execute"):
        with pytest.raises(messages.Conflict):
            decide(reopened, key, op)
    if queued:
        assert summary(reopened)["pending"]["total"] == 2
    decide(reopened, key, "verify_review")
    check = reopened.claim("web")
    assert check["payload"]["verify_only"]
    reopened.acknowledge(check["id"], "web", {"state": "confirmed", "verified": {"like": "已赞", "reply": "已答复"}})
    assert messages.detail(reopened, key)["state"] == "handled"
    with reopened.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges").fetchone()[0] == int(queued)
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()


@pytest.mark.parametrize("phase", ["before", "queued", "during"])
def test_old_absence_across_a_web_handover_never_unlocks_a_retry(approved, phase):
    store, key = approved
    decide(store, key, "execute")
    write = store.claim("web")
    store.acknowledge(write["id"], "web", {"state": "unknown", "verified": {"like": "已赞"}})
    decide(store, key, "verify_review")
    old = None if phase == "queued" else store.claim("web")
    absent = {"state": "failed", "not_applied": ["reply"]}
    if phase == "before":
        store.acknowledge(old["id"], "web", absent)
        assert messages.detail(store, key)["can_retry"]
    manual(store)
    if phase == "during":
        store.acknowledge(old["id"], "web", absent)
    assert not store.claim("web")
    row = messages.detail(store, key)
    assert row["web_recheck"] and not row["can_retry"]
    assert groups(store)["reply"]["pending"] == 1 and groups(store)["like"]["confirmed"] == 1
    with pytest.raises(messages.Conflict):
        decide(store, key, "retry_review")
    decide(store, key, "verify_review")
    current = store.claim("web")
    assert current["payload"]["previously_verified"] == {"like": "已赞"}
    store.acknowledge(current["id"], "web", absent)
    assert messages.detail(store, key)["can_retry"]
    assert groups(store)["reply"]["absent"] == 1


def test_other_topic_cannot_claim_a_pre_handover_request(approved):
    store, key = approved
    decide(store, key, "execute")
    peer = store.workspace.create("共享账号", business=store.scope["business_id"])
    manual(store.workspace.store(peer["business_id"], peer["topic_id"]))
    assert not store.claim("web")
    assert messages.detail(store, key)["web_recheck"]
    decide(store, key, "verify_review")
    assert store.claim("web")["payload"]["verify_only"]


def test_web_handover_preserves_actual_receipt_instead_of_issuing_a_second_job(approved):
    store, key = approved
    decide(store, key, "execute")
    command = store.claim("web")
    assert message_review.check_execution(store, command["id"], "web", submitting=True)["ok"]
    readiness.takeover(store, "operator", True)
    before = messages.detail(store, key)
    readiness.takeover(store, "operator", True)
    assert messages.detail(store, key)["revision"] == before["revision"]
    readiness.takeover(store, "operator", False)
    with pytest.raises(messages.Conflict):
        decide(store, key, "verify_review")
    store.acknowledge(command["id"], "web", {"state": "confirmed", "verified": {"like": "已赞", "reply": "已回复"}})
    assert messages.detail(store, key)["state"] == "handled"
    assert handover.tick(store) == "没有可执行的已通过通知"
    assert not store.claim("web")


def test_approval_during_manual_control_cannot_end_the_hold_via_scheduler(tmp_path, monkeypatch):
    from tests.plugins.test_operations_message_review import prepare
    from tests.plugins.test_operations_principal_ledger import login

    store, key = prepare(tmp_path, monkeypatch, "reply", ["like"], store=Workspaces(tmp_path).store())
    login(store)
    decide(store, key, "generate")
    readiness.takeover(store, "operator", True)
    decide(store, key, "approve")
    assert messages.detail(store, key)["web_recheck"]
    assert handover.tick(store) == "没有可执行的已通过通知"
    with store.connection() as db:
        assert readiness.web_held(db)
        assert not db.execute("SELECT 1 FROM directory.charges").fetchone()
    decide(store, key, "verify_review")
    assert store.claim("web")["payload"]["verify_only"]


def test_declining_a_busy_web_takeover_keeps_the_original_request_valid(approved):
    store, key = approved
    decide(store, key, "execute")
    before = messages.detail(store, key)
    assert readiness.takeover(store, "operator", True, only_if_idle=True)["needs_confirmation"]
    assert messages.detail(store, key)["revision"] == before["revision"]
    assert store.claim("web")["payload"]["message_id"] == key


def test_idle_only_request_checks_pending_notifications_from_sibling_topics(approved):
    store, key = approved
    decide(store, key, "execute")
    peer = store.workspace.create("另一个主题", business=store.scope["business_id"])
    second = store.workspace.store(peer["business_id"], peer["topic_id"])
    before = messages.detail(store, key)
    assert readiness.takeover(second, "viewer", True, only_if_idle=True)["needs_confirmation"]
    assert messages.detail(store, key)["revision"] == before["revision"]
    assert store.claim("web")["payload"]["message_id"] == key


def test_web_handover_does_not_let_another_topic_resume_an_old_comment(tmp_path):
    from tests.plugins.test_operations import action
    from tests.plugins.test_operations_principal_ledger import setup

    store = setup(Workspaces(tmp_path))
    original = store.reserve_action(action(), store.policy()[0])
    peer = store.workspace.create("另一个主题", business=store.scope["business_id"])
    second = store.workspace.store(peer["business_id"], peer["topic_id"])
    manual(second)
    assert store.claim("web") is None
    with store.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id=?", (original,)).fetchone()[0] == "blocked"
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()
    assert store.reserve_action(action(target="note:later"), store.policy()[0])
    assert store.claim("web")["payload"]["target"] == "note:later"


def test_web_handover_drops_other_topics_queued_private_read_but_keeps_login_probes(tmp_path):
    from tests.plugins.test_operations_principal_ledger import setup

    store = setup(Workspaces(tmp_path))
    private = store.enqueue("inbox", {"kind": "dm", "operator_dm": "receive", "account_id": "me"})
    probe = store.enqueue("account", {"account_id": "me"})
    peer = store.workspace.create("另一个主题", business=store.scope["business_id"])
    manual(store.workspace.store(peer["business_id"], peer["topic_id"]), expired=True)
    assert store.claim("web") is None
    assert store.command(private)["result"]["error_code"] == "WEB_TAKEOVER"
    assert store.claim("web")["id"] == probe

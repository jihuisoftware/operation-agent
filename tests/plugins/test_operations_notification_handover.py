"""Manual phone work can invalidate an approval or a prior finding of absence."""
import pytest

from plugins.operations import message_review, messages, phone_control
from plugins.operations.policy import local_day
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_message_review import decide, prepare
from tests.plugins.test_operations_phone_control import request
from tests.plugins.test_operations_principal_ledger import login


@pytest.fixture
def approved(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"], store=Workspaces(tmp_path).store())
    login(store)
    decide(store, ident, "generate")
    decide(store, ident, "approve")
    return store, ident


def handover(store):
    body = request(store)
    assert phone_control.control(store.workspace, body)["state"] == "held"
    assert phone_control.control(store.workspace, {"id": body["id"], "action": "release"})["state"] == "released"
    login(store)


def tick(store):
    version, policy = store.policy()
    return message_review.execute_approved_notifications(store, policy, local_day(policy), version)


@pytest.mark.parametrize("queued", [False, True])
def test_takeover_requires_a_new_read_before_any_scheduled_or_explicit_execution(approved, queued):
    store, ident = approved
    if queued:
        decide(store, ident, "execute")
    before = messages.detail(store, ident)
    handover(store)
    reopened = Workspaces(store.workspace.root).store()
    assert reopened.claim("web") is None
    assert tick(reopened) == "没有可执行的已通过通知"
    assert reopened.claim("web") is None
    view = messages.detail(reopened, ident)
    assert view["flow_state"] == "verify" and not view["can_retry"]
    assert "手机" in view["reason"] and view["revision"] != before["revision"]
    for across in (False, True):
        assert messages.listing(reopened, state="flow_execute", account_view=across)["total"] == 0
        assert messages.listing(reopened, state="flow_verify", account_view=across)["total"] == 1
    with pytest.raises(messages.Conflict):
        decide(reopened, ident, "execute")
    with pytest.raises(messages.Conflict):
        decide(reopened, ident, "retry_review")
    decide(reopened, ident, "verify_review")
    check = reopened.claim("web")
    assert check["payload"]["verify_only"]
    reopened.acknowledge(check["id"], "web", {"state": "confirmed", "verified": {"like": "已有点赞", "reply": "已有回复"}})
    assert messages.detail(reopened, ident)["state"] == "handled"
    with reopened.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0] == int(queued)
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_a_negative_check_from_before_takeover_cannot_enable_retry(approved):
    from tests.plugins.test_operations_notification_quality import groups, summary
    store, ident = approved
    decide(store, ident, "execute")
    command = store.claim("web")
    store.acknowledge(command["id"], "web", {"state": "unknown", "verified": {"like": "已赞"}})
    decide(store, ident, "verify_review")
    first = store.claim("web")
    store.acknowledge(first["id"], "web", {"state": "failed", "not_applied": ["reply"]})
    assert messages.detail(store, ident)["can_retry"]
    assert groups(store)["reply"]["absent"] == 1
    handover(store)
    assert not messages.detail(store, ident)["can_retry"]
    assert groups(store)["reply"]["pending"] == 1
    assert groups(store)["like"]["confirmed"] == 1
    assert summary(store)["pending"]["oldest"]["id"] == ident
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    decide(store, ident, "verify_review")
    second = store.claim("web")
    assert second["payload"]["previously_verified"] == {"like": "已赞"}
    store.acknowledge(second["id"], "web", {"state": "failed", "not_applied": ["reply"]})
    assert messages.detail(store, ident)["can_retry"]
    assert groups(store)["reply"]["absent"] == 1
    assert summary(store)["pending"]["total"] == 0
    decide(store, ident, "retry_review")
    next_command = store.claim("web")
    assert next_command["payload"]["previously_verified"] == {"like": "已赞"}
    assert not next_command["payload"]["verify_only"]


def test_new_approval_after_hand_back_can_be_scheduled(approved):
    store, ident = approved
    handover(store)
    messages.read_items(store, "reply", "me", [{"id": "second", "text": "新问题"}],
                        auto=False, day=local_day(store.policy()[1]))
    second, = [item["id"] for item in messages.listing(store)["items"] if item["id"] != ident]
    decide(store, second, "generate")
    decide(store, second, "approve")
    assert messages.listing(store, state="flow_execute")["total"] == 1
    tick(store)
    assert store.claim("web")["payload"]["message_id"] == second
    assert store.claim("web") is None


def test_read_only_handover_does_not_claim_credit_for_a_step_already_done(approved):
    from tests.plugins.test_operations_notification_quality import groups
    store, ident = approved
    handover(store)
    old = messages.detail(store, ident)
    assert old["phone_recheck"] is True
    decide(store, ident, "verify_review")
    check = store.claim("web")
    assert messages.detail(store, ident)["review_steps"] == {"like": "checking", "reply": "checking"}
    store.acknowledge(check["id"], "web", {"state": "failed", "not_applied": ["reply"],
                                            "verified": {"like": "人工已赞"}})
    assert not groups(store)
    assert messages.detail(store, ident)["review_steps"] == {"like": "confirmed", "reply": "absent"}
    decide(store, ident, "retry_review")
    fresh = store.claim("web")
    assert fresh["payload"]["previously_verified"] == {"like": "人工已赞"}
    store.acknowledge(fresh["id"], "web", {"state": "confirmed", "verified": {"reply": "回复确认"}})
    result = groups(store)
    assert list(result) == ["reply"]
    assert messages.detail(store, ident)["review_steps"] == {"like": "confirmed", "reply": "confirmed"}
    assert result["reply"]["attempts"] == result["reply"]["confirmed"] == 1


def test_check_started_before_takeover_cannot_enable_a_new_write(approved):
    store, ident = approved
    handover(store)
    decide(store, ident, "verify_review")
    check = store.claim("web")
    pause = request(store)
    assert phone_control.control(store.workspace, pause)["state"] == "waiting"
    store.acknowledge(check["id"], "web", {"state": "failed", "not_applied": ["like", "reply"]})
    assert phone_control.control(store.workspace, {"action": "release", "id": pause["id"]})["state"] == "released"
    login(store)
    info = messages.detail(store, ident)
    assert info["phone_recheck"] and not info["can_retry"]
    with pytest.raises(messages.Conflict):
        decide(store, ident, "retry_review")
    assert not store.claim("web")


def test_queued_read_cannot_run_after_another_phone_handover(approved):
    store, ident = approved
    handover(store)
    decide(store, ident, "verify_review")
    first = messages.detail(store, ident)["history"][-1]["command"]
    handover(store)
    assert store.claim("web") is None
    view = messages.detail(store, ident)
    assert view["phone_recheck"] and view["flow_state"] == "verify"
    decide(store, ident, "verify_review")
    fresh = store.claim("web")
    assert fresh["payload"]["verify_only"] and fresh["id"] != first
    assert not store.claim("web")


def test_replayed_release_does_not_reopen_a_fresh_approval(approved):
    store, ident = approved
    pause = request(store)
    phone_control.control(store.workspace, pause)
    release = {"action": "release", "id": pause["id"]}
    assert phone_control.control(store.workspace, release)["state"] == "released"
    old = messages.detail(store, ident)
    assert old["state"] == "review_verify"
    login(store)
    messages.read_items(store, "reply", "me", [{"id": "later", "text": "交还后"}],
                        auto=False, day=local_day(store.policy()[1]))
    second, = [item["id"] for item in messages.listing(store)["items"] if item["id"] != ident]
    decide(store, second, "generate")
    decide(store, second, "approve")
    fresh = messages.detail(store, second)
    assert phone_control.control(store.workspace, release)["state"] == "released"
    assert messages.detail(store, ident)["revision"] == old["revision"]
    assert messages.detail(store, second)["revision"] == fresh["revision"]
    tick(store)
    assert store.claim("web")["payload"]["message_id"] == second

"""Count approved notification steps without counting a verification or retry as a new approval."""
import json

from plugins.operations import messages
from plugins.operations.execution.quality import report
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations_message_review import decide, prepare


def request(store, identity, operation):
    decide(store, identity, operation)
    return store.claim("worker")


def summary(store, day=""):
    return report(store, day)["notifications"]


def groups(store):
    return {g["step"]: g for g in summary(store)["groups"]}


def test_independent_steps_and_readonly_recheck_keep_the_original_denominators(tmp_path, monkeypatch):
    store, key = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"])
    decide(store, key, "generate")
    decide(store, key, "approve")
    assert not groups(store)
    command = request(store, key, "execute")
    assert messages.detail(store, key)["review_steps"] == {"like": "executing", "reply": "executing"}
    store.acknowledge(command["id"], "worker", {"state": "confirmed", "verified": {"reply": "private evidence"}})
    current = groups(store)
    assert current["like"]["pending"] == current["reply"]["confirmed"] == 1
    assert current["like"]["confirmed"] == current["reply"]["pending"] == 0
    assert not report(store)["groups"]
    earlier = summary(store, "2001-01-01")
    assert not earlier["groups"] and earlier["pending"]["oldest"]["id"] == key
    assert "private evidence" not in json.dumps(earlier, ensure_ascii=False)
    verify = request(store, key, "verify_review")
    assert groups(store)["like"]["pending"] == 1
    store.acknowledge(verify["id"], "worker", {"state": "confirmed", "verified": {"like": "liked"}})
    current = groups(store)
    for item in current.values():
        assert item["requested"] == item["claimed"] == item["confirmed"] == item["attempts"] == 1
        assert item["pending"] == 0
    assert current["like"]["verified_by_check"] == current["like"]["checks"] == 1
    assert current["reply"]["verified_by_check"] == current["reply"]["checks"] == 0
    assert summary(store)["pending"]["total"] == 0


def test_retry_after_confirmed_absence_does_not_duplicate_the_already_verified_step(tmp_path, monkeypatch):
    store, key = prepare(tmp_path, monkeypatch, "reply", ["like", "reply"])
    decide(store, key, "generate")
    decide(store, key, "approve")
    first = request(store, key, "execute")
    store.acknowledge(first["id"], "worker", {"state": "unknown", "verified": {"reply": "done"}})
    probe = request(store, key, "verify_review")
    store.acknowledge(probe["id"], "worker", {"state": "failed", "not_applied": ["like"]})
    assert groups(store)["like"]["absent"] == 1 and summary(store)["pending"]["total"] == 0
    retry = request(store, key, "retry_review")
    assert messages.detail(store, key)["review_steps"] == {"reply": "confirmed", "like": "executing"}
    store.acknowledge(retry["id"], "worker", {"state": "confirmed", "verified": {"like": "ok"}})
    observed = groups(store)
    assert observed["reply"]["attempts"] == 1 and observed["like"]["attempts"] == 2
    assert observed["like"]["confirmed"] == observed["like"]["requested"] == 1
    assert observed["like"]["verified_by_check"] == 0
    assert messages.detail(store, key)["flow_state"] == "done"


def test_scope_and_unsubmitted_follow_do_not_leak_or_create_commands(tmp_path, monkeypatch):
    from tests.plugins.test_operations_principal_ledger import login

    directory = Workspaces(tmp_path)
    store, key = prepare(tmp_path, monkeypatch, "follow", ["follow"], store=directory.store())
    login(store, "me")
    for operation in ("generate", "approve", "execute"):
        decide(store, key, operation)
    queued = groups(store)["follow"]
    assert queued["queued"] == 1 and queued["claimed"] == 0 and queued["success_ratio"] is None
    other = directory.create("独立主题", business=store.scope["business_id"])
    sibling = directory.store(other["business_id"], other["topic_id"])
    assert not groups(sibling)
    assert messages.detail(store, key)["review_steps"] == {"follow": "queued"}
    other_view = messages.detail(sibling, key, account_view=True)
    assert other_view["read_only"] and "review_steps" not in other_view
    command = store.claim("worker")
    store.acknowledge(command["id"], "worker", {"state": "blocked", "submitted": False})
    item = groups(store)["follow"]
    assert item["blocked"] == 1 and item["pending"] == item["confirmed"] == 0
    assert key not in str(summary(store))
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1


def test_approval_without_steps_never_counts_as_execution(tmp_path, monkeypatch):
    store, key = prepare(tmp_path, monkeypatch, "reply", [])
    decide(store, key, "generate")
    decide(store, key, "approve")
    assert messages.detail(store, key)["flow_state"] == "done"
    assert not groups(store)


def test_followup_on_another_day_reconciles_the_initial_plan_only(tmp_path, monkeypatch):
    store, key = prepare(tmp_path, monkeypatch, "reply", ["reply"])
    date = ["2026-12-19"]
    monkeypatch.setattr("plugins.operations.message_review.local_day", lambda *_: date[0])
    decide(store, key, "generate")
    decide(store, key, "approve")
    command = request(store, key, "execute")
    store.acknowledge(command["id"], "worker", {"state": "unknown", "submitted": True})
    date[0] = "2026-12-20"
    check = request(store, key, "verify_review")
    store.acknowledge(check["id"], "worker", {"state": "failed", "not_applied": ["reply"], "submitted": False})
    pending, = summary(store, "2026-12-19")["groups"]
    assert pending["absent"] == 1
    retry = request(store, key, "retry_review")
    store.acknowledge(retry["id"], "worker", {"state": "confirmed", "verified": {"reply": "private"}})
    previous, = summary(store, "2026-12-19")["groups"]
    assert previous["requested"] == previous["confirmed"] == 1 and previous["attempts"] == 2
    assert not summary(store, "2026-12-20")["groups"]


def test_zhihu_approval_uses_the_selected_platform_and_excludes_private_evidence(tmp_path, monkeypatch):
    directory = Workspaces(tmp_path)
    store = directory.store()
    version, policy = store.policy()
    policy.update(topic="咨询", enabled=True, goal="回答问题", notification_platforms=["zhihu"])
    policy["modules"]["dm"] = True
    store.configure(policy, version)
    messages.read_items(store, "reply", "private-id", [{"id": "original", "text": "private-question"}],
                        auto=False, day="2026-12-20", platform="zhihu")
    key = messages.listing(store)["items"][0]["id"]
    monkeypatch.setattr("plugins.operations.workflow.generate",
                        lambda *a: {"actions": ["reply"], "reply": "private-answer", "reason": "建议"})
    decide(store, key, "generate")
    decide(store, key, "approve")
    command = request(store, key, "execute")
    store.acknowledge(command["id"], "worker", {"state": "confirmed", "verified": {"reply": "private-proof"}})
    result = summary(store)
    group, = result["groups"]
    assert group["platform"] == "zhihu" and group["confirmed"] == 1
    assert "private-" not in str(result)

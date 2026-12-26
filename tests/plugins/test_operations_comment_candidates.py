"""Skip known comment effects before reading the note, without relaxing the reservation gate."""
import json

import pytest

from plugins.operations import comment_generation, comment_outreach, workflow
from plugins.operations.execution import principals
from plugins.operations.store import Store
from plugins.operations.workspaces import Workspaces
from tests.plugins.test_operations import action, enable
from tests.plugins.test_operations_principal_ledger import DAY, count, login, settle, setup, switch_slot


def run(store, monkeypatch, targets, *, skip=(), before_reserving=None):
    calls = []

    def browser(owner, operation, payload, action_id=None):
        if operation == "interact":
            calls.append(("write", payload["target"]))
            command = owner.claim("web")
            assert action_id and command["kind"] == "interact" and command["payload"]["target"] == payload["target"]
            owner.acknowledge(command["id"], "web", {"state": "confirmed", "evidence": "本地测试回执"})
            return {"state": "confirmed", "evidence": "本地测试回执"}
        assert operation == "inbox"
        if not payload.get("read_comment"):
            return {"items": [{"id": target, "text": "相同标题"} for target in targets]}
        calls.append(("read", payload["target"]))
        return dict(ready=True, target=payload["target"], account_id="me", body="一篇公开笔记")

    def propose(owner, policy, day, kind, items, **kwargs):
        target = items[0]["id"]
        calls.append(("model", target))
        if before_reserving:
            before_reserving(owner, target)
        if target in skip:
            return {"actions": [], "skip_reason": "不适配"}
        return {"actions": [{"id": target, "text": "请问开放时间有变化吗？"}]}

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(comment_generation, "generate_proposals", propose)
    version, policy = store.policy()
    result = comment_outreach.run_comments(store, policy, DAY, version, "me")
    return calls, result


def skips(store):
    with store.connection() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT data FROM events WHERE kind='comment_skipped' ORDER BY id")]


def test_repeated_results_use_one_read_even_when_the_model_declines(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "operations.db")
    enable(store, limits={**store.policy()[1]["limits"], "comment": 1})
    calls, results = run(store, monkeypatch, ["note:a"] * 3 + ["note:b"], skip={"note:a"})
    assert calls == [("read", "note:a"), ("model", "note:a"),
                     ("read", "note:b"), ("model", "note:b"), ("write", "note:b")]
    assert [r["state"] for r in results] == ["skipped", "skipped", "skipped", "confirmed"]
    assert all("本轮" in r["reason"] for r in skips(store)[1:])


@pytest.mark.parametrize("kind", ["shared-topic", "other-slot", "migrated"])
def test_duplicate_costs_nothing_and_next_independent_note_gets_the_slot(tmp_path, monkeypatch, kind):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces(tmp_path / "directory")
    first = setup(directory)
    prior = first.reserve_action(action(), 1, DAY)
    settle(first, "confirmed")
    if kind == "other-slot":
        current = switch_slot(directory)
    elif kind == "shared-topic":
        from tests.plugins.test_operations_principal_ledger import configure
        business = first.scope["business_id"]
        topic = directory.create("其他主题", business=business)
        current = directory.store(business, topic["topic_id"])
        configure(current, "me")
        login(current)
    else:
        from tests.plugins.test_operations_portable_effects import transfer, restart
        directory, _ = transfer(tmp_path, first)
        current = restart(directory, first.scope)
    calls, result = run(current, monkeypatch, ["note:1", "note:next"])
    assert calls == [("read", "note:next"), ("model", "note:next"), ("write", "note:next")]
    assert [item["state"] for item in result] == ["skipped", "confirmed"]
    row, = skips(current)
    assert row["target"] == "note:1" and row["reason"]
    assert "prior_action_id" not in row and prior not in str(result)
    assert all(item["id"] != "note:1" for item in current.objects("inbox"))
    assert count(directory, "comment") == (1 if kind == "migrated" else 2)


def test_reservation_by_another_slot_while_deciding_does_not_abort_the_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces(tmp_path / "directory"))

    def intervene(owner, target):
        if target == "note:1":
            with owner.connection() as db:
                principals.record(db, "another-slot", "another-topic", action(), None, "private-record")

    calls, result = run(store, monkeypatch, ["note:1", "note:next"], before_reserving=intervene)
    assert [item for item in calls if item[0] == "write"] == [("write", "note:next")]
    assert result[0]["state"] == "skipped" and "private-record" not in str(result)
    assert count(store.workspace, "comment") == 1


def test_manual_rerun_pending_action_links_to_its_own_record_but_never_reopens_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces(tmp_path / "directory"))
    prior = store.reserve_action(action(), 1, DAY)
    settle(store, "unknown")
    store.manual_run_id = "new-request"
    calls, result = run(store, monkeypatch, ["note:1"])
    assert not calls and result[0]["state"] == "skipped"
    row, = skips(store)
    assert row["prior_action_id"] == prior and "核对" in row["reason"]
    assert (row["business_id"], row["topic_id"]) == (store.scope["business_id"], store.scope["id"])
    assert count(store.workspace, "comment") == 1


def test_same_manual_request_is_idempotent_but_a_new_request_can_revisit_a_settled_note(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces(tmp_path / "directory"))
    store.manual_run_id = "first-click"
    identity = store.reserve_action(action(), 1, DAY)
    settle(store, "confirmed")
    calls, _ = run(store, monkeypatch, ["note:1"])
    assert not calls and skips(store)[0]["prior_action_id"] == identity
    store.manual_run_id = "second-click"
    calls, _ = run(store, monkeypatch, ["note:1"])
    assert calls == [("read", "note:1"), ("model", "note:1"), ("write", "note:1")]


def test_non_duplicate_reservation_errors_still_stop_the_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = setup(Workspaces(tmp_path / "directory"))
    attempted = []

    def denied(payload, version, day):
        attempted.append(payload["target"])
        raise ValueError("达到账号共享额度")

    monkeypatch.setattr(store, "reserve_action", denied)
    with pytest.raises(ValueError, match="共享额度"):
        run(store, monkeypatch, ["note:1", "note:next"])
    assert attempted == ["note:1"] and not skips(store)

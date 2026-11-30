"""Notification plans require an exact operator decision and per-action evidence."""

import pytest

from plugins.operations import messages, message_review
from plugins.operations.store import Store


def prepare(tmp_path, monkeypatch, kind, actions):
    store = Store(tmp_path / "topic.db")
    version, policy = store.policy()
    policy.update(topic="答疑", enabled=True, paused=False, goal="回答问题")
    policy["modules"].update(comments=True, follow=True)
    store.configure(policy, version)
    messages.read_items(
        store,
        kind,
        "me",
        [{"id": "incoming", "text": "问题", "follows_me": True}],
        auto=False,
        day="2026-11-30",
    )
    (row,) = messages.listing(store)["items"]
    monkeypatch.setattr(
        "plugins.operations.workflow.generate",
        lambda *a: {
            "actions": actions,
            "reply": "答复" if "reply" in actions else "",
            "reason": "建议",
        },
    )
    return store, row["id"]


def decide(store, ident, op):
    revision = messages.detail(store, ident)["revision"]
    return message_review.decide(store, ident, {"operation": op, "revision": revision})


@pytest.mark.parametrize(
    "kind,actions",
    [
        ("reply", []),
        ("follow", []),
        ("follow", ["follow"]),
        ("reply", ["reply"]),
        ("reply", ["like"]),
        ("reply", ["like", "reply"]),
    ],
)
def test_review_lifecycle(tmp_path, monkeypatch, kind, actions):
    store, ident = prepare(tmp_path, monkeypatch, kind, actions)
    assert messages.detail(store, ident)["flow_state"] == "generate"
    decide(store, ident, "generate")
    assert messages.listing(store, state="flow_review")["total"] == 1
    assert store.claim("worker") is None
    decide(store, ident, "reject")
    assert messages.detail(store, ident)["flow_state"] == "generate"
    decide(store, ident, "generate")
    rev = messages.detail(store, ident)["revision"]
    decide(store, ident, "approve")
    with pytest.raises(messages.Conflict):
        message_review.decide(store, ident, {"revision": rev, "operation": "approve"})
    cmd = store.claim("worker")
    if actions:
        assert (
            cmd["kind"] == "message_review"
            and cmd["payload"]["proposal"]["actions"] == actions
        )
        assert messages.detail(store, ident)["state"] == "review_queued"
        message_review.check_execution(store, cmd["id"], "worker", submitting=True)
        assert messages.listing(store, state="flow_verify")["total"] == 1
        store.acknowledge(
            cmd["id"],
            "worker",
            {"state": "confirmed", "verified": {a: "回执" for a in actions[:-1]}},
        )
        assert messages.detail(store, ident)["flow_state"] == "verify"
        decide(store, ident, "verify_review")
        cmd = store.claim("worker")
        assert cmd["payload"]["verify_only"]
        store.acknowledge(
            cmd["id"],
            "worker",
            {"state": "confirmed", "verified": {a: "已核实" for a in actions}},
        )
    else:
        assert cmd is None
    assert messages.listing(store, state="flow_done")["total"] == 1


def test_reactions_are_informational(tmp_path, monkeypatch):
    store, ident = prepare(tmp_path, monkeypatch, "reaction", [])
    assert messages.detail(store, ident)["flow_state"] is None
    assert messages.listing(store, state="flow_generate")["total"] == 0
    with pytest.raises(ValueError):
        decide(store, ident, "generate")

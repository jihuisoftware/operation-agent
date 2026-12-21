"""A manual comparison is a private note on a weak lead, never reply evidence."""
from uuid import uuid4

from plugins.operations import messages
from plugins.operations.notification_intake import _normalize
from tests.plugins import test_operations_shared_inbox as shared

inbox = shared.inbox


def request(inbox, action, lead, *, status=200, **extra):
    _, _, _, client, route, scope, _ = inbox
    payload = {"action": action, "id": lead["id"], "review": lead["comparison"]["review"], **extra}
    response = client.post(route, params=scope, json=payload)
    assert response.status_code == status, response.text
    return response.json()


def confirm(inbox, lead, candidate, status=200):
    return request(inbox, "remember_comparison", lead, status=status,
                   message=candidate["message"], review=candidate["review"])


def test_explicit_comparison_is_reversible_without_changing_provenance_or_reply_state(inbox):
    store, send, listing, client, route, scope, _ = inbox
    received = send(comment="")
    weak, = listing()
    assert request(inbox, "compare_options", weak)["items"] == []
    shared.web(store)
    shared.web(store, post="different", comment="another")
    shared.web(store, native=False, comment="unverified")
    candidate, = request(inbox, "compare_options", weak)["items"]
    assert candidate["comment"] == shared.COMMENT and candidate["text"] == "可以介绍一下吗？"
    assert shared.DEVICE not in str(candidate) and "sender_id" not in candidate
    original = messages.detail(store, candidate["message"])
    assert confirm(inbox, weak, candidate) == {"state": "compared"}
    assert send(action="receipt", comment="")["state"] == "manual"
    saved, = listing()
    assert saved["state"] == "manual" and not saved["comment"] and "message" not in saved
    assert saved["comparison"]["comment"] == shared.COMMENT
    assert candidate["text"] not in str(saved)
    assert messages.detail(store, candidate["message"]) == original
    assert store.claim("viewer") is None
    assert request(inbox, "clear_comparison", saved) == {"state": "cleared"}
    assert "comment" not in listing()[0]["comparison"]
    confirm(inbox, weak, candidate, 400)
    fresh, = listing()
    revised, = request(inbox, "compare_options", fresh)["items"]
    confirm(inbox, fresh, revised)
    request(inbox, "clear_comparison", saved, status=400)
    client.post(route, params=scope, json={"action": "withdraw", "id": received["id"]}).raise_for_status()
    assert not listing() and messages.detail(store, candidate["message"]) == original
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.phone_comment_checks").fetchone()
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_comparison_rechecks_selection_candidate_and_original_comment_before_recording(inbox):
    store, send, listing, client, route, scope, _ = inbox
    send(comment="")
    shared.web(store)
    shared.web(store, comment="other")
    first, = listing()
    options = request(inbox, "compare_options", first)["items"]
    candidate = next(row for row in options if row["comment"] == shared.COMMENT)
    other = next(row for row in options if row["comment"] == "other")
    confirm(inbox, first, dict(candidate, message=other["message"]), 400)
    send(comment="", event=str(uuid4()), device="d" * 64)
    second = listing()[0]
    confirm(inbox, second, candidate, 400)
    item = {"id": shared.COMMENT, "sender_id": "reader", "note_id": shared.POST,
            "comment_id": shared.COMMENT, "text": "内容已改"}
    messages.read_items(store, "reply", shared.ACCOUNT, _normalize("reply", [item]), auto=False, day="2026-12-19")
    confirm(inbox, first, candidate, 400)
    updated = next(row for row in request(inbox, "compare_options", first)["items"]
                   if row["comment"] == shared.COMMENT)
    assert updated["text"] == "内容已改"
    confirm(inbox, first, updated)
    shared.web(store)
    assert listing()[1]["comparison"]["changed"]
    moved = store.workspace.create("其他主题", business=scope["business_id"])
    for selected in (moved, scope):
        client.put("/api/plugins/operations/workspaces/selection", json=selected).raise_for_status()
    request(inbox, "compare_options", second, status=400)
    assert not client.get(route, params=moved).json()["items"]


def test_candidates_are_bounded_and_require_live_access_even_if_the_list_stays_open(inbox):
    store, send, listing, _, _, _, _ = inbox
    send(comment="")
    weak, = listing()
    for idx in range(13):
        shared.web(store, comment=f"comment{idx}")
    page = request(inbox, "compare_options", weak)
    assert len(page["items"]) == 10
    older = request(inbox, "compare_options", weak, before=page["next"])
    assert older["next"] is None
    assert len({row["message"] for row in page["items"] + older["items"]}) == 13
    request(inbox, "compare_options", weak, before=True, status=400)
    send(event=str(uuid4()))
    strong = listing()[0]
    assert "comparison" not in strong
    request(inbox, "compare_options", weak, id=strong["id"], status=400)
    version, policy = store.policy()
    policy["receive"]["reply"] = False
    store.configure(policy, version)
    request(inbox, "compare_options", weak, status=400)
    confirm(inbox, weak, page["items"][0], 400)
    assert store.claim("viewer") is None


def test_reopening_the_same_account_or_plan_requires_a_new_comparison(inbox):
    from plugins.operations import login_status

    store, send, listing, _, _, _, _ = inbox
    send(comment="")
    shared.web(store)
    lead, = listing()
    candidate, = request(inbox, "compare_options", lead)["items"]
    for state, account in (("logged_out", ""), ("logged_in", shared.ACCOUNT)):
        login_status.observe(store, dict(platform="xiaohongshu", account_id=account, state=state, worker="viewer"))
    confirm(inbox, lead, candidate, 400)
    current, = listing()
    fresh, = request(inbox, "compare_options", current)["items"]
    version, policy = store.policy()
    store.configure({**policy, "goal": "核对评论来源"}, version)
    confirm(inbox, current, fresh, 400)
    assert "comment" not in listing()[0]["comparison"]

"""A local review never proves delivery, releases a duplicate guard or grants another fill."""
import json
import time

from plugins.operations import login_status, readiness
from tests.plugins import test_operations_web_draft_lessons as drafts

lesson = drafts.lesson


def uncertain(lesson):
    store, call, _, _ = lesson
    _, comparison, choice = drafts._verified_draft(store, call)
    preview = call("preview", prior=comparison, **choice)
    return call("fill", prior=comparison, ticket=preview["ticket"], accept_autosave=True, **choice)


def view(call, *, pending=True, code=200, **extra):
    query = dict(page=1, uncertain_only=False, pending_only=pending, issued=int(time.time()))
    return call("history", rule=None, code=code, **{**query, **extra})


def decide(call, current, choice, **extra):
    row = current["items"][0]
    args = dict(page=current["page"], uncertain_only=current["uncertain_only"], pending_only=current["pending_only"],
                issued=current["issued"], position=0, choice=choice, review=row["choices"][choice])
    return call("review_fill", rule=None, **{**args, **extra})


def test_local_review_is_reversible_and_does_not_change_the_original_result_or_allow_resending(lesson):
    store, call, login, _ = lesson
    grant = uncertain(lesson)
    waiting = view(call)
    assert waiting["pending"] == 1 and "choices" not in waiting["items"][0]
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-60")
    pending = view(call)
    assert set(pending["items"][0]["choices"]) == {"draft", "public", "handled"}
    assert all(word not in json.dumps(pending, ensure_ascii=False) for word in
               (grant["attempt"], login["account_id"], "早春", "茶🍵", "effect", "https://"))
    decide(call, pending, "draft", choice_override=True, code=400)
    decide(call, pending, "draft", review=pending["items"][0]["choices"]["public"], code=400)
    done = decide(call, pending, "draft")
    assert done["pending"] == 0 and done["uncertain"] == 1 and not done["items"]
    decide(call, pending, "draft", code=400)
    current = view(call, pending=False)
    item, = current["items"]
    assert item["resolution"] == "draft" and item["reviewed_at"] and item["transfer"] == "uncertain"
    assert set(item["choices"]) == {"reopen"}
    old = call("history", rule=None, page=1, uncertain_only=True)
    assert set(old["items"][0]) == {"started", "training", "transfer", "public_check"}
    duplicate, = call("compare", prior=call())["drafts"]
    assert duplicate["transfer"] == "uncertain" and "option" not in duplicate
    assert decide(call, current, "reopen")["pending"] == 1
    decide(call, pending, "draft", code=400)
    decide(call, view(call), "public")
    assert view(call, pending=False)["items"][0]["resolution"] == "public"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                              "SELECT 1 FROM write_permits").fetchone()
        assert db.execute("SELECT outcome FROM directory.web_draft_transfers").fetchone()[0] == "uncertain"


def test_scope_observation_and_page_changes_invalidate_an_open_review(lesson):
    store, call, login, _ = lesson
    uncertain(lesson)
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-60")
    review = view(call)
    for change in (dict(issued=review["issued"] - 91), dict(issued=review["issued"] + 90),
                   dict(position=True), dict(position=1), dict(sample=2), dict(pending_only=False)):
        decide(call, review, "handled", **change, code=400)
    with store.connection() as db:
        db.execute("INSERT INTO directory.web_draft_checks SELECT effect,'page','matched','2026-01-01T00:00:00Z' "
                   "FROM directory.web_draft_transfers")
    decide(call, review, "handled", code=400)
    fresh = view(call)
    assert fresh["pending"] == 1 and fresh["items"][0]["public_check"]["state"] == "matched"
    login_status.observe(store, dict(login, account_id="other"))
    decide(call, fresh, "handled", code=400)
    login_status.observe(store, login)
    decide(call, fresh, "handled", code=400)
    latest = view(call)
    readiness.takeover(store, "desk", False)
    decide(call, latest, "handled", code=400)

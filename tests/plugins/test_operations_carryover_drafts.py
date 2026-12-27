"""Pending editor outcomes are independent of submitted actions and notification messages."""
import json
import time
from datetime import UTC, datetime

from plugins.operations import attention, login_status, readiness, topic_summary
from tests.plugins import test_operations_carryover_notices as alerts
from tests.plugins import test_operations_web_draft_reviews as review

clock = alerts.clock
lesson = review.lesson
MOMENT = datetime(2026, 11, 5, 1, 30, tzinfo=UTC)


def queue(store, day="2026-11-05"):
    return attention.listing(store, "carryover", day=day)


def previous(lesson):
    store, _, _, _ = lesson
    review.uncertain(lesson)
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-86400")


def test_day_cutoff_pending_and_reopening_under_the_same_account_only(clock, lesson):
    store, call, login, _ = lesson
    previous(lesson)
    assert "drafts" not in queue(store, "2026-11-04")
    page = queue(store)
    assert page["total"] == 0 and not page["items"] and "inbox" not in page
    assert page["drafts"] == dict(total=1, oldest_day="2026-11-04",
                                  sites=[dict(site=login["platform"], name="演示站", total=1, oldest_day="2026-11-04")])
    assert all(value not in json.dumps(page, ensure_ascii=False)
               for value in (login["account_id"], "茶🍵", "早春", "effect", "http", "attempt", "review"))
    info = topic_summary.topic_row(store.workspace, store.scope, MOMENT)["carryover"]
    assert info["drafts"] == {"total": 1, "oldest_day": "2026-11-04"} and not info["count"]
    login_status.observe(store, dict(login, account_id="other"))
    assert "drafts" not in queue(store)
    login_status.observe(store, login)
    review.decide(call, review.view(call), "handled")
    assert "drafts" not in queue(store)
    review.decide(call, review.view(call, pending=False), "reopen")
    assert queue(store)["drafts"]["total"] == 1
    clock(minutes=16)
    store.claim("desk", busy=True)
    assert "drafts" not in queue(store)


def test_draft_reminders_negotiate_support_and_never_redispatch_after_check(clock, lesson):
    store, call, _, _ = lesson
    previous(lesson)
    assert not alerts.poll(store, carryover_drafts=True, takeover=True)
    readiness.takeover(store, "desk", False)
    clock(seconds=10)
    assert not alerts.poll(store, carryover_inbox=True)
    clock(seconds=10)
    reminder, = alerts.poll(store, carryover_drafts=True)
    assert "跨日待核对 1 条" in reminder["message"] and "2026-11-04" in reminder["message"]
    assert "演示站" not in str(reminder) and "private-account" not in str(reminder)
    readiness.takeover(store, "desk", True)
    # A fresh page binding is needed after reacquiring control.
    from plugins.operations import web_control
    with store.connection() as db:
        generation = web_control.revision(store, db)
    current = review.view(call, generation=generation)
    review.decide(call, current, "draft", generation=generation)
    readiness.takeover(store, "desk", False)
    clock(seconds=50)
    assert not alerts.poll(store, carryover_drafts=True)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()


def test_scope_timezone_and_confirmed_readbacks_are_excluded(clock, lesson):
    store, _, _, _ = lesson
    review.uncertain(lesson)
    version, policy = store.policy()
    store.configure(dict(policy, timezone="America/Los_Angeles"), version)
    assert "drafts" not in queue(store)
    clock(seconds=6)
    assert queue(store)["drafts"]["oldest_day"] == "2026-11-04"
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET outcome='filled', started=?", (time.time() - 86400,))
    assert "drafts" not in queue(store)
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET outcome='uncertain', topic='other'")
    assert "drafts" not in queue(store)

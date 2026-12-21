"""A foreground appointment is a one-off approval, not a background platform grant."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from zoneinfo import ZoneInfo

import pytest

from plugins.operations import operator_plan, search_lesson_access, search_lessons
from plugins.operations.planning.revisions import stamp
from tests.plugins import test_operations_article_lessons as articles

lesson = articles.lesson
TERM = "TeaMarker"


@pytest.fixture
def booking(lesson, monkeypatch):
    call, store, _ = articles.verified(lesson)
    from plugins.operations import search_schedule
    now = datetime.now(ZoneInfo("Asia/Shanghai")).replace(hour=8, minute=59, second=0, microsecond=0)
    clock = [now.timestamp()]
    monkeypatch.setattr(search_schedule, "now", lambda: clock[0])
    status = call("status")
    ctx = dict(session=status["session"], revision=status["revision"])
    fields = dict(**ctx, review=status["timing"]["review"], at="09:00", keyword=TERM)
    return call, store, clock, ctx, fields


def start(ctx, approved, **override):
    return {**ctx, "ticket": approved["ticket"], "keyword": TERM, "mode": "search",
            "guard_version": 1, **override}


def test_due_search_rechecks_exact_word_consumes_once_and_reports_only_counts(booking):
    call, store, clock, ctx, fields = booking
    before = stamp(store.workspace, store.scope["business_id"])
    approved = call("schedule_create", **fields)
    pending = approved["timing"]["booking"]
    assert pending["state"] == "waiting" and pending["due"] == clock[0] + 60
    assert stamp(store.workspace, store.scope["business_id"]) != before
    status = call("status")
    assert "ticket" not in status and status["timing"]["booking"] == pending
    plan = operator_plan.snapshot(store.workspace, store.scope["business_id"])
    notes = str(plan["planning_limits"])
    assert "09:00" in notes and "预约搜索" in notes
    for secret in (TERM, approved["ticket"], "public.example.org"):
        assert secret not in notes
    with store.connection() as db:
        data = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert TERM not in data and approved["ticket"] not in data
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
    call("schedule_create", **fields, code=400)
    call("schedule_begin", **start(ctx, approved), code=400)
    clock[0] += 60
    for wrong in ({"keyword": TERM.lower()}, {"ticket": "f" * 32}, {"session": "earlier"}, {"mode": "trial"}):
        call("schedule_begin", **start(ctx, approved, **wrong), code=400)
    permit = call("schedule_begin", **start(ctx, approved))
    call("schedule_begin", **start(ctx, approved), code=400)
    gate = dict(revision=ctx["revision"], attempt=permit["attempt"])
    for phase in ("navigate", "ready", "observe"):
        call("gate", phase=phase, **gate)
    result = call("finish", **gate, ids=["post_book"], links=["plain"])
    assert result["article_choices"][0]["index"] == 0
    assert result["timing"]["booking"]["state"] == "success"
    assert result["timing"]["booking"]["count"] == 1
    call("schedule_begin", **start(ctx, approved), code=400)
    stats = search_lessons.catalog(store)["items"][0]["quality"]["search"]
    assert stats["success"] == stats["started"] == 2
    assert not store.objects("source")
    assert "收到 1 条结果" in str(operator_plan.snapshot(store.workspace, store.scope["business_id"])["planning_limits"])


@pytest.mark.parametrize("reason", ["cancel", "pause", "change", "manual"])
def test_cancellation_expiry_and_scope_changes_cannot_replay(lesson, booking, reason):
    call, store, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    item = approved["timing"]["booking"]
    def cancel():
        stopped = call("schedule_cancel", **ctx, id=item["id"])
        assert stopped["timing"]["booking"]["state"] == "cancelled"

    def pause():
        scope = {k: lesson[2][k] for k in ("site", "account", "epoch")}
        search_lesson_access.change(store, dict(**scope, action="pause", version=1, revision=ctx["revision"]))

    def change():
        version, policy = store.policy()
        policy["goal"] = "别的资料"
        store.configure(policy, version)

    {"cancel": cancel, "pause": pause, "change": change, "manual": lambda: articles.search(call)}[reason]()
    clock[0] += 60
    call("schedule_begin", **start(ctx, approved), code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert not db.execute("SELECT 1 FROM commands").fetchone()


def test_late_timer_misses_the_authorized_minute(booking):
    call, _, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    clock[0] += 120
    call("schedule_begin", **start(ctx, approved), code=400)
    assert call("status")["timing"]["booking"]["state"] == "expired"


def test_reteaching_article_returns_a_fresh_approval_for_the_new_revision(booking):
    call, _, _, _, fields = booking
    link = articles.search(call)
    updated = articles.teach(call, link, "main")
    assert updated["timing"]["review"] != fields["review"]
    fields.update(revision=updated["revision"])
    call("schedule_create", **fields, code=400)
    fields.update(review=updated["timing"]["review"])
    assert call("schedule_create", **fields)["timing"]["booking"]["state"] == "waiting"


def test_two_timer_callbacks_obtain_only_one_lease_and_no_unattended_retry(lesson, booking):
    call, store, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    clock[0] += 60
    request = {**lesson[2], **start(ctx, approved), "action": "schedule_begin"}

    def trigger(_):
        try:
            return search_lessons.request(store, request)["attempt"]
        except ValueError as error:
            assert "预约" in str(error)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempt, = [ticket for ticket in pool.map(trigger, range(2)) if ticket]
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.account_leases").fetchone()[0] == 1
    call("cancel", revision=ctx["revision"], attempt=attempt)
    assert call("status")["timing"]["booking"]["state"] == "unknown"
    call("schedule_begin", **start(ctx, approved), code=400)


@pytest.mark.parametrize(("month", "day", "at"), [(3, 8, "02:30"), (11, 1, "01:30")])
def test_missing_and_repeated_minutes_are_not_unique_appointments(booking, month, day, at):
    call, store, clock, _, fields = booking
    zone = "America/New_York"
    version, policy = store.policy()
    policy.update(timezone=zone, work_start="00:00", work_end="23:59")
    store.configure(policy, version)
    clock[0] = datetime(2026, month, day, 0, 1, tzinfo=ZoneInfo(zone)).timestamp()
    status = call("status")
    call("schedule_create", **{**fields, "at": at, "review": status["timing"]["review"]}, code=400)
    assert "booking" not in call("status")["timing"]


def test_schedule_validates_shift_and_policy_again_at_dispatch_gate(booking):
    call, store, clock, ctx, fields = booking
    for bad in ({"at": "08:58"}, {"at": "22:01"}, {"at": "25:00"}, {"at": 900},
                {"review": "other"}, {"keyword": "012345"}):
        call("schedule_create", **{**fields, **bad}, code=400)
    approved = call("schedule_create", **fields)
    clock[0] += 60
    permit = call("schedule_begin", **start(ctx, approved))
    version, policy = store.policy()
    policy["modules"].update(research=False, industry=True)
    store.configure(policy, version)
    gate = dict(revision=ctx["revision"], attempt=permit["attempt"])
    call("gate", **gate, phase="navigate", code=400)
    call("cancel", **gate)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert "pending" not in json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])


def test_old_confirmation_cannot_create_a_new_search_after_cancellation(booking):
    call, _, _, ctx, fields = booking
    before = call("schedule_create", **fields)["timing"]["booking"]
    cancelled = call("schedule_cancel", **ctx, id=before["id"])
    call("schedule_create", **fields, code=400)
    again = call("schedule_create", **{**fields, "review": cancelled["timing"]["review"]})
    call("schedule_cancel", **ctx, id=before["id"], code=400)
    assert call("status")["timing"]["booking"]["id"] == again["timing"]["booking"]["id"]


def test_topic_switch_is_terminal_even_after_switching_back(lesson, booking):
    call, store, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    with store.workspace.connection() as db:
        search_lesson_access.deselect(db, "different-topic")
        search_lesson_access.deselect(db, store.scope["id"])
    assert call("status")["timing"]["booking"]["state"] == "cancelled"
    clock[0] += 60
    call("schedule_begin", **start(ctx, approved), code=400)


def test_window_generation_change_and_missing_the_minute_prevent_late_dispatch(lesson, booking):
    from plugins.operations import workspace_broker

    call, store, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    with store.workspace.connection() as db:
        db.execute("UPDATE read_endpoints SET seen=seen-120 WHERE account=?", (store.scope["account"],))
    workspace_broker.poll(store.workspace, store.scope["account"], lesson[2]["worker"], True, read_protocol=2)
    clock[0] += 60
    fresh = call("status")
    assert fresh["session"] != ctx["session"]
    call("schedule_begin", **start(ctx, approved, session=fresh["session"]), code=400)
    clock[0] += 61
    assert call("status")["timing"]["booking"]["state"] == "expired"
    assert "已过期" in str(operator_plan.snapshot(store.workspace, store.scope["business_id"])["planning_limits"])

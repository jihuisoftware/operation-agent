"""Lost responses can relinquish only their own outstanding search, never grant another."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from plugins.operations import search_lessons
from tests.plugins import test_operations_search_series as series

lesson = series.lesson
booking = series.booking


@pytest.mark.parametrize("reading", [False, True])
def test_cancel_after_committed_finish_keeps_counts_and_retires_only_its_successor(booking, reading):
    call, store, clock, ctx, fields = booking
    first = call("schedule_reading" if reading else "schedule_series", **ctx, times=series.TIMES,
                 keyword=fields["keyword"], review=fields["review"])
    step = series.begin(booking, first)
    lost = call("finish", **step, ids=["post_a"], links=["plain"])
    assert lost["previous_id"] == first["timing"]["booking"]["id"]
    call("cancel", **step, worker="other", code=400)
    call("cancel", **dict(step, attempt="other"), code=400)
    assert call("status")["timing"]["booking"]["state"] == "waiting"
    call("cancel", **step, reason="unknown")
    call("cancel", **step, code=400)
    status = call("status")
    item = status["timing"]["booking"]
    assert item["state"] == "cancelled" and item["remaining"] == []
    assert item["completed"] == [{"at": "09:00", "count": 1}]
    assert "ticket" not in status and "cleanup" not in item
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
    clock[0] = item["due"]
    call("schedule_next", **series.one.start(ctx, lost), code=400)


def test_late_cleanup_cannot_stop_a_claimed_slot_or_the_following_appointment(booking):
    call, _, _, _, _ = booking
    step = series.begin(booking, series.arm(booking))
    second = call("finish", **step, ids=["one"])
    later = series.begin(booking, second)
    call("cancel", **step, code=400)
    third = call("finish", **later, ids=["two"])
    call("cancel", **step, code=400)
    assert call("status")["timing"]["booking"] == third["timing"]["booking"]
    call("cancel", **later)


def test_creation_cleanup_requires_matching_request_and_review_even_on_same_window(booking):
    call, store, clock, ctx, fields = booking
    ref = dict(request_id="a" * 32, review=fields["review"])
    call("schedule_create", **fields, request_id="invalid", code=400)
    lost = call("schedule_create", **fields, request_id=ref["request_id"])
    assert lost["request_id"] == ref["request_id"]
    status = call("status")
    assert status["timing"]["supports_abandon"] is True
    assert ref["request_id"] not in str(status) and "ticket" not in status
    with store.connection() as db:
        data = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert all(value not in data for value in (ref["request_id"], lost["ticket"], fields["keyword"]))
    call("schedule_abandon", **ctx, **dict(ref, request_id="b" * 32), code=400)
    call("schedule_abandon", **dict(ctx, session="other"), **ref, code=400)
    call("schedule_abandon", **ctx, **ref)
    status = call("status")["timing"]
    assert status["booking"]["state"] == "cancelled"
    newer = call("schedule_create", **dict(fields, review=status["review"]), request_id=ref["request_id"])
    call("schedule_abandon", **ctx, **ref, code=400)
    clock[0] = newer["timing"]["booking"]["due"]
    call("schedule_begin", **series.one.start(ctx, lost), code=400)
    permit = call("schedule_begin", **series.one.start(ctx, newer))
    call("schedule_abandon", **ctx, **dict(ref, review=status["review"]), code=400)
    call("cancel", revision=ctx["revision"], attempt=permit["attempt"])


def test_claim_and_lost_receipt_cleanup_cannot_both_win(lesson, booking):
    call, store, clock, ctx, _ = booking
    step = series.begin(booking, series.arm(booking))
    second = call("finish", **step, ids=["one"])
    clock[0] = second["timing"]["booking"]["due"]
    start = series.one.start(ctx, second)
    barrier = Barrier(2)

    def race(body):
        barrier.wait(timeout=5)
        try:
            return search_lessons.request(store, {**lesson[2], **body})
        except ValueError as exc:
            assert "预约" in str(exc) or "搜索已结束" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        claimed, stopped = pool.map(race, [dict(action="schedule_next", **start), dict(action="cancel", **step)])
    assert (claimed is None) != (stopped is None)
    item = call("status")["timing"]["booking"]
    assert item["state"] == ("running" if claimed else "cancelled")
    assert item["completed"] == [{"at": "09:00", "count": 1}]
    call("schedule_next", **start, code=400)
    if claimed:
        call("cancel", revision=ctx["revision"], attempt=claimed["attempt"])
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()

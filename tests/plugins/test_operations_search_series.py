"""One receipt unlocks only the next approved search. Missed or redundant work never advances."""
import json

import pytest

from plugins.operations import operator_plan, search_lessons, search_lesson_access
from tests.plugins import test_operations_search_schedule as one

lesson = one.lesson
booking = one.booking
TIMES = ["09:00", "09:01", "09:02"]


def arm(booking, times=TIMES, code=200):
    call, _, _, ctx, fields = booking
    return call("schedule_series", **ctx, times=times, keyword=fields["keyword"], review=fields["review"], code=code)


def begin(booking, reply):
    call, _, clock, ctx, _ = booking
    clock[0] = reply["timing"]["booking"]["due"]
    permit = call("schedule_next", **one.start(ctx, reply))
    gate = dict(revision=ctx["revision"], attempt=permit["attempt"])
    for phase in ("navigate", "ready", "observe"):
        call("gate", **gate, phase=phase)
    return gate


def test_new_hits_advance_one_slot_and_repeat_ends_the_series(booking):
    call, store, clock, ctx, _ = booking
    first = arm(booking, [*TIMES, "09:03"])
    assert first["timing"]["booking"]["remaining"] == TIMES[1:] + ["09:03"]
    clock[0] += 60
    call("schedule_begin", **one.start(ctx, first), code=400)
    gate = begin(booking, first)
    # An invalid finish and a replay must never expose a future ticket.
    call("finish", **gate, ids=["post_a", "post_a"], code=400)
    second = call("finish", **gate, ids=["post_a", "post_b"])
    call("finish", **gate, ids=["post_a"], code=400)
    assert second["ticket"] != first["ticket"] and "ticket" not in call("status")
    item = second["timing"]["booking"]
    assert item["at"] == TIMES[1] and item["completed"] == [{"at": TIMES[0], "count": 2}]
    call("schedule_next", **one.start(ctx, second), code=400)
    clock[0] += 60
    call("schedule_next", **one.start(ctx, first), code=400)
    call("schedule_next", **one.start(ctx, second, keyword="替换关键词"), code=400)
    third = call("finish", **begin(booking, second), ids=["post_c", "post_a"], links=["plain", "plain"])
    assert third["timing"]["booking"]["completed"][-1] == {"at": "09:01", "count": 2, "added": 1}
    assert [row.get("added") for row in third["article_choices"]] == [True, False]
    with store.connection() as db:
        data = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert not any(secret in data for secret in (one.TERM, first["ticket"], third["ticket"], "post_a"))
    end = call("finish", **begin(booking, third), ids=["post_b", "post_c"])
    item = end["timing"]["booking"]
    assert item["completed"][-1]["added"] == 0 and item["stopped"] == "unchanged"
    assert item["remaining"] == [] and "ticket" not in end
    notes = str(operator_plan.snapshot(store.workspace, store.scope["business_id"])["planning_limits"])
    assert "09:01" in notes and "新增 1 条" in notes and "没有新增" in notes
    assert all(value not in notes for value in (one.TERM, "post_a", "public.example.org", "09:03"))
    assert search_lessons.catalog(store)["items"][0]["quality"]["search"]["started"] == 4
    assert not store.objects("source")


@pytest.mark.parametrize("times", [[], ["09:00"], ["09:00", "09:00"], ["09:01", "09:00"],
    ["09:00", "23:55"], ["09:00", True], [f"09:{i:02d}" for i in range(13)]])
def test_every_time_must_be_future_ordered_in_shift_and_bounded(booking, times):
    arm(booking, times, code=400)
    assert "booking" not in booking[0]("status")["timing"]


def test_no_catchup_when_prior_result_lands_in_the_next_slot(booking):
    call, _, clock, ctx, _ = booking
    first = arm(booking)
    clock[0] = first["timing"]["booking"]["due"] + 55
    permit = call("schedule_next", **one.start(ctx, first))
    gate = dict(revision=ctx["revision"], attempt=permit["attempt"])
    for phase in ("navigate", "ready", "observe"):
        call("gate", **gate, phase=phase)
    clock[0] += 6
    result = call("finish", **gate, ids=["post_a"])
    item = result["timing"]["booking"]
    assert item["stopped"] == "late" and not item["remaining"] and "ticket" not in result
    assert item["completed"] == [{"at": "09:00", "count": 1}]


@pytest.mark.parametrize("reason", ["empty", "cancel", "lost", "pause", "done"])
def test_closed_series_cannot_restart_or_fall_back_to_single_approval(lesson, booking, reason):
    call, store, clock, ctx, _ = booking
    first = arm(booking, TIMES[:2])
    reply = call("finish", **begin(booking, first), ids=[] if reason == "empty" else ["post_a"])
    item = reply["timing"]["booking"]
    if reason == "empty":
        assert item["stopped"] == "empty" and not item["remaining"] and "ticket" not in reply
        return
    assert "ticket" not in call("status")
    if reason == "cancel":
        call("schedule_cancel", **ctx, id=first["timing"]["booking"]["id"], code=400)
        closed = call("schedule_cancel", **ctx, id=item["id"])
        assert closed["timing"]["booking"]["completed"] == item["completed"]
    elif reason == "pause":
        scope = {k: lesson[2][k] for k in ("site", "account", "epoch")}
        search_lesson_access.change(store, dict(**scope, action="pause", version=1, revision=ctx["revision"]))
    else:
        gate = begin(booking, reply)
        if reason == "lost":
            call("cancel", **gate)
            assert call("status")["timing"]["booking"]["state"] == "unknown"
        else:
            done = call("finish", **gate, ids=["post_b"])
            assert "ticket" not in done and len(done["timing"]["booking"]["completed"]) == 2
    clock[0] = item["due"] + 1
    call("schedule_next", **one.start(ctx, reply), code=400)
    call("schedule_begin", **one.start(ctx, reply), code=400)
    with store.connection() as db:
        record = json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])
        assert "proof" not in record["booking"]
        assert "seen" not in record["booking"]

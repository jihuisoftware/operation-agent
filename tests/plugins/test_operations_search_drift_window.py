"""Only a live scheduled search may freeze its learned rule after a page change."""
import json

import pytest

from tests.plugins import test_operations_search_schedule as schedule
from tests.plugins import test_operations_search_series as series

booking = schedule.booking
lesson = schedule.lesson


def start(booking, grouped):
    call, _, clock, ctx, fields = booking
    if grouped:
        approved = series.arm(booking)
        return series.begin(booking, approved)
    approved = call("schedule_create", **fields)
    clock[0] = approved["timing"]["booking"]["due"]
    permit = call("schedule_begin", **schedule.start(ctx, approved))
    request = dict(revision=ctx["revision"], attempt=permit["attempt"])
    call("gate", phase="navigate", **request)
    call("gate", phase="observe", **request)
    return request


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("change", ["timeout", "settings"])
def test_stale_drift_cannot_replace_a_verified_rule_or_advance_a_booking(booking, grouped, change):
    call, store, clock, ctx, _ = booking
    prior = call("status")
    request = start(booking, grouped)
    if change == "timeout":
        clock[0] += 31
    else:
        version, policy = store.policy()
        store.configure({**policy, "goal": "新的采集计划"}, version)
    call("drift", **request, reason="layout", code=400)
    call("cancel", **request)
    current = call("status")
    assert not current.get("blocked") and current["rule"] == prior["rule"]
    assert current["revision"] == ctx["revision"] and current["article"] == prior["article"]
    assert current["timing"]["booking"]["state"] not in ("running", "waiting")
    with store.connection() as db:
        state = json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])
        assert "pending" not in state and "remaining" not in state["booking"]
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges UNION ALL SELECT 1 FROM commands").fetchone()


@pytest.mark.parametrize("grouped", [False, True])
def test_live_layout_drift_freezes_once_and_stops_remaining_searches(booking, grouped):
    call, store, _, ctx, _ = booking
    request = start(booking, grouped)
    frozen = call("drift", **request, reason="layout")
    assert frozen["blocked"] == "layout" and frozen["revision"] == ctx["revision"] + 1
    call("drift", **request, reason="layout", code=400)
    with store.connection() as db:
        state = json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])
        assert state["booking"]["state"] == "failed" and "remaining" not in state["booking"]
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()

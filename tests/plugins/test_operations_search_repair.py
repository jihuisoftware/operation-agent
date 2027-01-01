"""A new search candidate must not revive the frozen rule or inherit its approvals."""
import json

import pytest

from plugins.operations import login_status
from tests.plugins import test_operations_search_lessons as search
from tests.plugins import test_operations_search_schedule as schedule

lesson = search.lesson
booking = schedule.booking
ENTRY = {"path": "/find", "parameter": "keyword"}
UPDATED = {**ENTRY, "layout": "list"}


def freeze(call):
    verified = search._verify(call, call("save", revision=0, rule=search.RULE))
    revision = verified["revision"]
    grant = call("begin", revision=revision, mode="search", keyword="茶叶")
    return call("drift", revision=revision, attempt=grant["attempt"], reason="layout")


def test_discovery_on_frozen_rule_needs_new_consent_and_two_trials(lesson):
    call, directory, *_ = lesson
    frozen = freeze(call)
    revision = frozen["revision"]
    request = dict(revision=revision, entry=ENTRY, keyword="重新发现")
    for fields in ({}, {"repair_version": True}, {"repair_version": 2}):
        call("probe", **request, **fields, code=400)
    request["repair_version"] = 1
    permit = call("probe", **request, advance=False)
    assert permit["blocked"] == "layout" and permit["repair_version"] == 1 and permit["entry"] == ENTRY
    proof = dict(revision=revision, attempt=permit["attempt"])
    call("suggest", **proof, rule=UPDATED, count=1, code=400)
    for phase in ("navigate", "ready", "observe"):
        gate = call("gate", phase=phase, **proof)
        assert gate["blocked"] == "layout" and gate["repair_version"] == 1
        call("gate", phase=phase, **proof, code=400)
    call("finish", **proof, ids=["untrusted"], code=400)
    call("suggest", **proof, rule=search.RULE, count=1, code=400)
    result = call("suggest", **proof, rule=UPDATED, count=1)
    assert result["suggestion"] == {"rule": UPDATED, "count": 1}
    assert call("status") == frozen
    call("suggest", **proof, rule=UPDATED, count=1, code=400)
    call("begin", mode="search", keyword="茶叶", revision=revision, code=400)
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
        data = json.loads(db.execute("SELECT data FROM search_lessons").fetchone()[0])
        assert "rule" not in data and "recent" not in data and "pending" not in data
        assert "重新发现" not in str(data) and "/find" not in str(data)
    fresh = call("replace", revision=revision, rule=UPDATED)
    assert fresh["version"] == 2 and fresh["passes"] == 0 and fresh["rule"] == UPDATED
    call("probe", **{**request, "revision": fresh["revision"]}, code=400)
    call("begin", revision=fresh["revision"], mode="search", keyword="茶叶", code=400)
    prior, = call("history")["history"]
    assert prior["blocked"] == "layout" and prior["quality"]["search"]["started"] == 1
    assert search._verify(call, fresh)["passes"] == 2


@pytest.mark.parametrize("phase", ["navigate", "observe", "suggest", "save"])
def test_switching_site_login_back_invalidates_only_the_original_session(lesson, phase):
    call, directory, context, *_ = lesson
    store = directory.store()

    def observe(account):
        login_status.observe(store, dict(worker=context["worker"], platform=context["site"],
                                         state="logged_in", account_id=account))

    observe("123")
    original = call("status")["session"]
    observe("123")
    assert call("status")["session"] == original
    permit = call("probe", revision=0, entry=ENTRY, keyword="示范", advance=False)
    proof = dict(revision=0, attempt=permit["attempt"])
    for step in ("navigate", "observe"):
        if phase == step:
            break
        call("gate", phase=step, **proof)
    if phase == "save":
        call("suggest", **proof, rule=UPDATED, count=1)
    observe("456")
    observe("123")
    if phase == "save":
        call("save", revision=0, session=original, rule=UPDATED, code=400)
    elif phase == "suggest":
        call("suggest", **proof, rule=UPDATED, count=1, code=400)
    else:
        call("gate", **proof, phase=phase, code=400)
    current = call("status")
    assert current["session"] != original and current["rule"] is None
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert call("save", session=current["session"], revision=current["revision"], rule=UPDATED)["passes"] == 0


def test_site_login_change_cancels_the_old_search_booking_without_forgetting_the_lesson(lesson, booking):
    call, store, clock, ctx, fields = booking
    approved = call("schedule_create", **fields)
    login_status.observe(store, dict(worker=lesson[2]["worker"], platform=lesson[2]["site"],
                                     state="verification", account_id=""))
    current = call("status")
    assert current["timing"]["booking"]["state"] == "cancelled"
    assert current["rule"] == search.RULE and current["passes"] == 2
    assert current["article"]["passes"] == 2
    clock[0] += 60
    call("schedule_begin", **schedule.start(ctx, approved), code=400)
    assert not store.objects("source")

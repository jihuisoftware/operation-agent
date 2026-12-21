"""A new date or enrollment must not turn a lost phone handoff into a fresh transfer."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest

from plugins.operations import operator_memory, phone_drafts, phone_trials, platform_trials
from tests.plugins import test_operations_phone_trials as trials
from tests.plugins import test_operations_trial_reports as reports

shop = trials.shop
pilot = trials.pilot


def change(pilot, *actions):
    store, ctx, _, draft = pilot
    with store.workspace.connection() as db:
        row, = operator_memory.records(db, store.scope["business_id"], "candidate")
    assert row["id"] == draft["candidate_id"]
    for action in actions:
        row = operator_memory.decide(store, "candidate", row["id"],
            dict(epoch=ctx["epoch"], revision=row["revision"], action=action))
    return row


def duplicate(pilot, **fields):
    store, _, key, draft = pilot
    day = (date.fromisoformat(draft["day"]) - timedelta(days=7)).isoformat()
    other = key.rsplit(":", 1)[0] + ":" + day
    store.put("platform_draft", {**draft, "day": day, **fields}, other)
    return other


def request(ctx, card, device="b"):
    return dict(ctx, id=card["id"], revision=card["revision"], action="trial_prepare",
                device=device * 64, event=str(uuid4()))


def test_competing_dated_copies_only_one_phone_and_one_unresolved_hold(pilot):
    store, ctx, _, _ = pilot
    duplicate(pilot)
    first, second = trials.listing(store, ctx)
    reads = []
    for device, item in zip("ab", (first, second), strict=True):
        body = request(ctx, item, device)
        consent = phone_drafts.handle(store, body)
        reads.append(dict(body, action="trial_read", review=consent["review"]))

    def transfer(body):
        try:
            return phone_drafts.handle(store, body)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(transfer, reads))
    assert sum(bool(value) for value in results) == 1
    held, = [row for row in trials.listing(store, ctx) if row["held"]]
    blocked, = [row for row in trials.listing(store, ctx) if not row["held"]]
    expected = dict(day=held["day"], reference=held["handoff"]["reference"])
    assert blocked["duplicate_handoff"] == expected
    assert next(row for row in platform_trials.drafts(store) if row["id"] == blocked["id"])["duplicate_handoff"] == expected
    with pytest.raises(ValueError, match="交接"):
        phone_drafts.handle(store, request(ctx, blocked))
    with pytest.raises(ValueError, match="交接"):
        platform_trials.record(store, blocked["id"], dict(epoch=ctx["epoch"], action="release", revision=0,
            url=trials.URL + "post/first", account_id="test-shop"))
    assert len(store.objects("trial_handoff")) == 1 and not store.objects("platform_receipt")


def test_unresolved_copy_holds_across_a_new_enrollment_but_old_approvals_cannot_close_it(pilot, monkeypatch):
    store, ctx, key, data = pilot
    held = reports.handoff(store, ctx)
    new = change(pilot, "stop", "restore", "enroll", "manual")
    other = duplicate(pilot, trial_started=new["started"])
    rows = {row["id"]: row for row in trials.listing(store, ctx)}
    assert rows[key]["handoff"]["reconcile_only"] and rows[other]["duplicate_handoff"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, reports.report(ctx, held))
    with pytest.raises(ValueError):
        phone_drafts.handle(store, request(ctx, rows[key]))
    with pytest.raises(ValueError):
        phone_drafts.handle(store, request(ctx, rows[other]))
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 121)
    phone_drafts.handle(store, dict(ctx, action="trial_clear", id=key, revision=rows[key]["revision"]))
    current, = trials.listing(store, ctx)
    assert current["id"] == other and "duplicate_handoff" not in current
    assert phone_drafts.handle(store, request(ctx, current))["title"] == data["title"]


def test_stopped_trial_accepts_only_a_fresh_manual_report_and_never_reopens_execution(pilot):
    store, ctx, key, _ = pilot
    original = reports.handoff(store, ctx)
    change(pilot, "stop")
    fresh, = trials.listing(store, ctx)
    assert fresh["held"] and fresh["handoff"]["reconcile_only"]
    plan, = platform_trials.drafts(store)
    assert plan["handoff"] == fresh["handoff"]
    assert plan["inactive_trial"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, reports.report(ctx, original))
    saved = platform_trials.record(store, key, reports.report(ctx, fresh))
    assert saved["after_handoff"] and saved["origin"] == "operator"
    assert not trials.listing(store, ctx)
    with pytest.raises(ValueError):
        platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=saved["revision"], action="measure",
            day=fresh["day"], value=5, name="收藏", definition="收藏数", unit="次"))
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert not platform_trials.subjects(store, change(pilot, "restore", "enroll", "manual"))


def test_a_different_manuscript_remains_available_and_only_verified_content_can_be_reconciled(pilot):
    store, ctx, key, _ = pilot
    reports.handoff(store, ctx)
    other = duplicate(pilot, body="完全不同的书会安排。")
    rows = {item["id"]: item for item in trials.listing(store, ctx)}
    assert phone_drafts.handle(store, request(ctx, rows[other]))["bytes"]
    trials.change_draft(store, key, {"body": "这不是原交接内容"})
    changed = next(item for item in trials.listing(store, ctx) if item["id"] == key)
    assert changed["held"] and changed["unverified_handoff"] and "handoff" not in changed and not changed["can_clear"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, reports.report(ctx, rows[key]))
    change(pilot, "stop")
    assert not trials.listing(store, ctx)
    with pytest.raises(ValueError):
        platform_trials.record(store, key, reports.report(ctx, rows[key]))


def test_old_confirmation_cannot_follow_normalized_copy_through_a_clear(pilot, monkeypatch):
    store, ctx, key, _ = pilot
    trials.change_draft(store, key, {"title": "咖啡 Café"})
    other = duplicate(pilot, title="咖啡 Cafe\u0301 ")
    initial = {item["id"]: item for item in trials.listing(store, ctx)}
    old = request(ctx, initial[other])
    old.update(action="trial_read", review=phone_drafts.handle(store, old)["review"])
    first = request(ctx, initial[key], "a")
    first.update(action="trial_read", review=phone_drafts.handle(store, first)["review"])
    phone_drafts.handle(store, first)
    rows = {item["id"]: item for item in trials.listing(store, ctx)}
    assert rows[other]["duplicate_handoff"]["reference"] == rows[key]["handoff"]["reference"]
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 121)
    phone_drafts.handle(store, dict(ctx, action="trial_clear", id=key, revision=rows[key]["revision"]))
    with pytest.raises(ValueError):
        phone_drafts.handle(store, old)
    current = next(item for item in trials.listing(store, ctx) if item["id"] == other)
    assert phone_drafts.handle(store, request(ctx, current))["title"] == current["title"]


def test_stopped_trial_without_a_verified_original_cannot_be_adopted_as_a_new_hold(pilot):
    store, ctx, key, data = pilot
    reports.handoff(store, ctx)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.effect') WHERE kind='trial_handoff'")
    change(pilot, "stop")
    assert not trials.listing(store, ctx)
    row, = platform_trials.drafts(store)
    assert row["unverified_handoff"] and not row["handoff"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=0, action="release",
            account_id="shop", url=trials.URL + "post/one", published_day=data["day"]))
    assert store.objects("trial_handoff")[0]["held"]

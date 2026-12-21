"""A phone handoff is unresolved until a human verifies the post on the platform."""
from datetime import date, timedelta

import pytest

from plugins.operations import operator_plan, phone_drafts, platform_trials
from plugins.operations.planning.revisions import stamp
from tests.plugins import test_operations_phone_trials as support

pilot = support.pilot
shop = support.shop


def handoff(store, ctx):
    phone_drafts.handle(store, support.prepare(store, ctx))
    return support.listing(store, ctx)[0]


def report(ctx, card, **updates):
    fields = dict(account_id="bookshop", action="release", epoch=ctx["epoch"], revision=0,
                  url=support.URL + "post/coffee", published_day=card["day"], handoff_version=card["handoff"]["version"])
    return {**fields, **updates}


def test_handoff_invalidates_the_plan_and_a_lost_report_can_be_read_on_either_screen(pilot, monkeypatch):
    store, ctx, key, data = pilot
    directory = store.workspace
    business = store.scope["business_id"]
    initial = stamp(directory, business)
    card = handoff(store, ctx)
    assert stamp(directory, business) != initial
    before, = operator_plan.snapshot(directory, business)["drafts"]
    assert before["handoff"] == card["handoff"]
    assert not before["publication_url"]
    # A release form opened before the transfer cannot silently confirm a phone handoff.
    with pytest.raises(ValueError, match="交接"):
        platform_trials.record(store, key, dict(epoch=ctx["epoch"], action="release", revision=0,
                                                 account_id="bookshop", url=support.URL + "post/coffee"))
    tomorrow = (date.fromisoformat(data["day"]) + timedelta(days=1)).isoformat()
    monkeypatch.setattr(platform_trials, "local_day", lambda *_: tomorrow)
    payload = report(ctx, card)
    platform_trials.record(store, key, payload)
    with pytest.raises(ValueError, match="刷新"):
        platform_trials.record(store, key, payload)
    visible, = platform_trials.drafts(store)
    assert visible["publication_day"] == data["day"]
    assert visible["after_handoff"] and not visible.get("handoff")
    projection = phone_drafts.handle(store, dict(ctx, action="trial_list"))
    assert not projection["items"]
    receipt, = projection["reported"]
    assert receipt == {"id": key, "title": data["title"], "platform": data["platform"],
                       "published_day": data["day"], "account": "bookshop", "url": payload["url"]}
    assert len(store.objects("platform_receipt")) == 1
    assert not store.objects("metric")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_clear_and_new_transfer_invalidate_an_old_report_without_releasing_the_new_hold(pilot, monkeypatch):
    from plugins.operations import phone_trials

    store, ctx, key, _ = pilot
    original = handoff(store, ctx)
    payload = report(ctx, original)
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 123)
    phone_drafts.handle(store, dict(ctx, action="trial_clear", id=key, revision=original["revision"]))
    with pytest.raises(ValueError, match="交接"):
        platform_trials.record(store, key, payload)
    current = handoff(store, ctx)
    with pytest.raises(ValueError, match="交接"):
        platform_trials.record(store, key, payload)
    assert support.listing(store, ctx) == [current]
    assert not store.objects("platform_receipt")


def test_only_verified_public_links_with_an_account_and_possible_date_can_close_a_handoff(pilot):
    store, ctx, key, _ = pilot
    card = handoff(store, ctx)
    for invalid in ({"account_id": ""}, {"account_id": None}, {"published_day": "2000-01-01"},
                    {"published_day": "2999-01-01"}, {"published_day": None}, {"url": support.URL},
                    {"url": support.URL + "?utm_source=mobile"},
                    {"url": support.URL + "post/1?access_token=private"}, {"url": "https://other.example/item/1"}):
        with pytest.raises(ValueError):
            platform_trials.record(store, key, report(ctx, card, **invalid))
    assert support.listing(store, ctx) == [card]
    assert not store.objects("platform_receipt")


def test_review_date_blocks_new_transfers_but_allows_reconciling_an_existing_one(pilot, monkeypatch):
    from plugins.operations import phone_trials

    store, ctx, key, _ = pilot
    first = handoff(store, ctx)
    later = (date.fromisoformat(first["day"]) + timedelta(days=8)).isoformat()
    monkeypatch.setattr(phone_trials, "local_day", lambda *_: later)
    assert support.listing(store, ctx)[0]["held"]
    with pytest.raises(ValueError):
        support.prepare(store, ctx)
    saved = platform_trials.record(store, key, report(ctx, first))
    assert saved["after_handoff"]


def test_an_earlier_publication_cannot_close_another_drafts_hold_via_a_tracking_alias(pilot):
    store, ctx, key, data = pilot
    earlier = (date.fromisoformat(data["day"]) - timedelta(days=7)).isoformat()
    alt = key.rsplit(":", 1)[0] + ":" + earlier
    store.put("platform_draft", dict(data, day=earlier), alt)
    platform_trials.record(store, alt, dict(epoch=ctx["epoch"], action="release", revision=0,
                                            url=support.URL + "post/coffee?utm_source=share", account_id="bookshop"))
    card = handoff(store, ctx)
    with pytest.raises(ValueError, match="登记了同一作品"):
        platform_trials.record(store, key, report(ctx, card))
    assert support.listing(store, ctx)[0]["held"]
    assert len(store.objects("platform_receipt")) == 1

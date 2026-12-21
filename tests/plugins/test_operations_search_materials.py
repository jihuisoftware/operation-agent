"""Revisit only approved saved versions discovered by this topic's scheduled searches."""
from datetime import date, timedelta
import json

import pytest

from plugins.operations import source_library
from tests.plugins import test_operations_search_series as series
from tests.plugins import test_operations_phone_articles as phones

lesson = series.lesson
booking = series.booking
articles = phones.articles


def setup(booking):
    call, store, _, ctx, fields = booking
    link = articles.search(call)
    key = phones.save(call, link)
    return key, call, store, ctx, fields


def browse(call, ctx, result, code=200):
    response = call("schedule_sources", **ctx, id=result["timing"]["booking"]["id"], code=code)
    return response["materials"] if code == 200 else response


def pin(call, ctx, result, row, enabled=True, code=200):
    return call("schedule_pin", **ctx, id=result["timing"]["booking"]["id"], source=row["id"],
                review=row["review"], enabled=enabled, code=code)


def test_prior_slot_is_available_after_the_latest_search_changes_and_requires_manual_reuse(lesson, booking):
    key, call, store, ctx, _ = setup(booking)
    phones.api(lesson, "receive", **phones.record(lesson))
    first = series.arm(booking, series.TIMES[:2])
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample", "post_new"], links=["plain"] * 2)
    browse(call, ctx, second, code=400)
    done = call("finish", **series.begin(booking, second), ids=["post_book"], links=["plain"])
    assert "materials" not in done and key not in json.dumps(done)
    material, = browse(call, ctx, done)
    assert material["id"] == key and material["title"] == articles.TITLE
    assert material["times"] == ["09:00"] and material["shares"] == 1
    assert not material["selected"] and material["url"] == phones.ORIGIN + articles.PATH
    policy = store.policy()[1]
    tomorrow = (date.fromisoformat(material["day"]) + timedelta(days=1)).isoformat()
    assert not source_library.available_sources(store, policy, tomorrow)
    pin(call, ctx, done, material)
    assert [s["id"] for s in source_library.available_sources(store, policy, tomorrow)] == [key]
    pin(call, ctx, done, material, code=400)
    refreshed, = browse(call, ctx, done)
    assert refreshed["selected"]
    pin(call, ctx, done, refreshed, enabled=False)
    assert not source_library.available_sources(store, policy, tomorrow)
    pin(call, ctx, done, material, code=400)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()
    assert len(store.objects("source")) == 1
    assert source_library.detail(store, key)["web_observations"]["reads"] == 1


def test_same_url_is_grouped_but_never_substitutes_a_later_edition(booking):
    key, call, store, ctx, _ = setup(booking)
    first = series.arm(booking)
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample"], links=["plain"])
    done = call("finish", **series.begin(booking, second), ids=["post_privateExample"], links=["plain"])
    row, = browse(call, ctx, done)
    assert row["times"] == ["09:00", "09:01"]
    replacement = phones.save(call, articles.search(call), text=articles.TEXT + "更新后的新版本")
    assert replacement != key
    assert not browse(call, ctx, done)
    pin(call, ctx, done, row, code=400)
    assert not source_library.pins(store, store.policy()[1]["topic"])


@pytest.mark.parametrize("change", ["recycle", "mutate", "rule", "day", "manual_pin", "next_group"])
def test_source_and_group_must_still_match_at_confirmation(booking, change):
    key, call, store, ctx, fields = setup(booking)
    scheduled = call("schedule_create", **fields)
    booking[2][0] += 60
    permit = call("schedule_begin", **series.one.start(ctx, scheduled))
    token = dict(revision=ctx["revision"], attempt=permit["attempt"])
    for phase in ("navigate", "observe"):
        call("gate", **token, phase=phase)
    result = call("finish", **token, ids=["post_privateExample"], links=["plain"])
    row, = browse(call, ctx, result)
    if change == "recycle":
        phones.remove(store, "source", [key], block=True)
    if change == "mutate":
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.text',?) WHERE id=?", (articles.TEXT + "编辑", key))
    if change == "rule":
        call("article_forget", **ctx)
    if change == "day":
        booking[2][0] += 86400
    if change == "manual_pin":
        source_library.reuse(store, key, {"enabled": True, "version": store.policy()[0]})
    if change == "next_group":
        call("schedule_create", **{**fields, "review": result["timing"]["review"], "at": "10:00"})
    pin(call, ctx, result, row, code=400)
    assert len(store.objects("source_pin")) == int(change == "manual_pin")
    if change in ("rule", "next_group"):
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM directory.scheduled_source_hits").fetchone()


def test_withdrawn_phone_observation_invalidates_review_but_not_the_original_material(lesson, booking):
    key, call, store, ctx, _ = setup(booking)
    phones.api(lesson, "receive", **phones.record(lesson))
    first = series.arm(booking)
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample"], links=["plain"])
    stopped = call("schedule_cancel", **ctx, id=second["timing"]["booking"]["id"])
    row, = browse(call, ctx, stopped)
    assert row["shares"] == 1
    phones.api(lesson, "withdraw", id=phones.api(lesson)["items"][0]["id"])
    pin(call, ctx, stopped, row, code=400)
    refreshed, = browse(call, ctx, stopped)
    assert refreshed["shares"] == 0 and refreshed["id"] == key
    pin(call, ctx, stopped, refreshed)
    assert source_library.pins(store, store.policy()[1]["topic"]) == {key}


def test_same_id_with_different_slash_and_newly_saved_address_cannot_create_a_retroactive_hit(booking):
    key, call, _, ctx, _ = setup(booking)
    first = series.arm(booking)
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample", "post_book"],
                  links=["slash", "plain"])
    result = call("schedule_cancel", **ctx, id=second["timing"]["booking"]["id"])
    assert not result["timing"]["booking"].get("matched")
    phones.save(call, articles.search(call), path="/post/book")
    assert not browse(call, ctx, result)
    pin(call, ctx, result, {"id": key, "review": "f" * 64}, code=400)


def test_purge_clears_hit_history_and_preserves_the_phone_withdrawal_fence(lesson, booking):
    key, call, store, ctx, _ = setup(booking)
    shared = phones.record(lesson)
    phones.api(lesson, "receive", **shared)
    first = series.arm(booking)
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample"], links=["plain"])
    result = call("schedule_cancel", **ctx, id=second["timing"]["booking"]["id"])
    original, = browse(call, ctx, result)
    receipt = phones.remove(store, "source", [key])
    phones.change(store.workspace, {"action": "purge", "confirmed": True, "id": receipt})
    assert not browse(call, ctx, result)
    pin(call, ctx, result, original, code=400)
    assert phones.api(lesson, "receive", **shared)["state"] == "withdrawn"
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM scheduled_source_hits").fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

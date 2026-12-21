"""Old readers must not reuse disputed samples or turn private measurements public."""
import json
import sqlite3

import pytest

from plugins.operations import operator_planning
from plugins.operations.store import encoded
from tests.plugins import test_operations_trial_attribution as support
from tests.plugins import test_operations_trial_web_check as web

lesson = web.lesson


def public(store):
    # The 0.3 reader only understands the public visibility contract.
    return {row["id"] for row in store.objects("metric") if row.get("visibility", "public") == "public"}


def test_visibility_round_trip_preserves_inherited_explicit_and_private_values(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    day = receipt["day"]
    first = support.measure(store, ctx, key, day)
    support.imported(store, day, "copy", publication_id=receipt["url"], visibility="public")
    support.imported(store, day, "private", publication_id=receipt["url"], visibility="internal")
    support.imported(store, day, "unrelated")
    original = {row["id"]: row for row in store.objects("metric")}
    support.compare(call, link, True)
    assert public(store) == {"metric:unrelated"}
    support.imported(store, day, "arrived-late", publication_id=receipt["url"])
    assert public(store) == {"metric:unrelated"}
    assert next(m for m in store.objects("metric") if m["id"] == first)["value"] == 8
    support.compare(call, link, False)
    assert public(store) == {first, "metric:copy", "metric:arrived-late", "metric:unrelated"}
    after = {row["id"]: row for row in store.objects("metric")}
    assert {k: after[k] for k in original} == original


def test_old_recheck_cannot_overwrite_a_pending_author_check_or_restore_another_rows_visibility(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    first = support.measure(store, ctx, key, receipt["day"])
    permit = support.byline.start(call, link)
    call("article_byline_finish", **link, **support.byline.reply(permit, "other", ""))
    stale, = store.objects("platform_receipt")
    stale["web_check"] = {"state": "same", "observed_at": stale["reported_at"]}
    with store.connection() as db:
        with pytest.raises(sqlite3.IntegrityError, match="新版"):
            db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(stale), "receipt:" + key))
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','internal') WHERE id=?", (first,))
    fresh = support.byline.start(call, link)
    call("article_byline_finish", **link, **support.byline.reply(fresh, "shop", ""))
    assert store.objects("metric")[0]["visibility"] == "internal"
    assert not operator_planning.inputs(store, receipt["day"])[2]


def test_database_from_previous_build_adopts_existing_hold_before_rollback(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    first = support.measure(store, ctx, key, receipt["day"])
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.web_check',json(?)) WHERE id=?",
                   (json.dumps(dict(state="different",disputes=["text"])), "receipt:" + key))
    reopened = store.workspace.store()
    assert first not in public(reopened)
    support.compare(call, link, False)
    assert first in public(reopened)

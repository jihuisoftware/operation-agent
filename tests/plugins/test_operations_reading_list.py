"""Review an exact earlier result only after an opt-in and a new foreground confirmation."""
import json

import pytest

from plugins.operations import source_library
from tests.plugins import test_operations_search_series as series

lesson = series.lesson
booking = series.booking
articles = series.one.articles
PATH = articles.PATH


def collect(booking, *, keep=True):
    call, _, _, ctx, fields = booking
    first = call("schedule_reading" if keep else "schedule_series", **ctx, review=fields["review"],
                 keyword=fields["keyword"], times=series.TIMES[:2])
    result = call("finish", **series.begin(booking, first), ids=["post_privateExample", "post_book", "post_other"],
                  links=["plain", "slash", ""])
    last = call("finish", **series.begin(booking, result), ids=["post_tea"], links=["plain"])
    return result, last


def open_request(booking, last, path=PATH):
    return dict(booking[3], path=path, batch=last["timing"]["booking"].get("list_group", "missing"))


def test_prior_search_needs_an_exact_destination_and_a_separate_read_then_save(booking):
    call, store, _, ctx, _ = booking
    first, last = collect(booking)
    assert [r.get("listed_at") for r in first["article_choices"]] == ["09:00", "09:00"]
    with store.connection() as db:
        stored = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert "privateExample" not in stored and "post_book" not in stored and "TeaMarker" not in stored
    target = open_request(booking, last)
    for path in (PATH + "/", "/post/book", "/post/other", "/post/tea", "/post/unknown", "/ja" + PATH):
        call("article_list_open", **{**target, "path": path}, code=400)
    call("article_list_open", **{**target, "batch": "other"}, code=400)
    start = call("article_list_open", **target)
    ref = {**target, "attempt": start["attempt"]}
    call("article_list_landed", **ref, code=400)
    call("article_list_go", **{**ref, "path": "/post/book/"}, code=400)
    call("article_list_go", **ref)
    call("article_list_go", **ref, code=400)
    call("article_list_landed", **{**ref, "path": "/post/book/"}, code=400)
    landed = call("article_list_landed", **ref)
    assert not store.objects("source") and not landed.get("preview")
    call("article_list_open", **{**target, "path": "/post/book/"}, code=400)
    link = dict(ctx, search=landed["reading"])
    call("article_begin", **link, path=PATH, mode="teach", guard_version=1, code=400)
    call("article_begin", **link, path=PATH + "/", mode="read", guard_version=1, code=400)
    call("article_begin", **link, path=PATH, mode="read", code=400)
    begin = call("article_begin", **link, path=PATH, mode="read", guard_version=1)
    call("article_observe", **link, attempt=begin["attempt"], path=PATH)
    preview = call("article_finish", **link, attempt=begin["attempt"], layout="article", digest=articles.digest(PATH))
    assert not store.objects("source")
    approved = dict(**link, path=PATH, title=articles.TITLE, text=articles.TEXT, preview=preview["preview"])
    saved = call("article_save", **approved)
    call("article_save", **approved, code=400)
    assert source_library.detail(store, saved["source_id"])["web_observations"]["searches"] == 1
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()


def test_default_series_retains_no_reading_list(booking):
    call, store, _, _, _ = booking
    first, last = collect(booking, keep=False)
    assert "listed_at" not in first["article_choices"][0]
    assert "list_group" not in last["timing"]["booking"]
    call("article_list_open", **open_request(booking, last), code=400)
    with store.connection() as db:
        assert "shortlist" not in json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])["booking"]


@pytest.mark.parametrize("flag", ["", "slash", None])
def test_newer_observation_supersedes_the_old_literal_even_if_it_is_now_a_control(booking, flag):
    call, _, _, ctx, fields = booking
    first = call("schedule_reading", **ctx, review=fields["review"], keyword=fields["keyword"], times=series.TIMES[:2])
    second = call("finish", **series.begin(booking, first), ids=["post_privateExample"], links=["plain"])
    extra = {} if flag is None else {"links": [flag]}
    final = call("finish", **series.begin(booking, second), ids=["post_privateExample"], **extra)
    call("article_list_open", **open_request(booking, final), code=400)


def test_old_result_token_never_becomes_a_new_preview_grant(booking):
    call, store, _, ctx, _ = booking
    _, last = collect(booking)
    target = open_request(booking, last)
    begin = call("article_list_open", **target)
    ref = dict(target, attempt=begin["attempt"])
    call("article_list_go", **ref)
    landed = call("article_list_landed", **ref)
    call("article_list_clear", **ctx, batch=target["batch"])
    call("article_begin", **ctx, path=PATH, search=landed["reading"], mode="read", guard_version=1, code=400)
    with store.connection() as db:
        record = json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])
        assert "picked" not in record and "shortlist" not in record["booking"]


@pytest.mark.parametrize("reason", ["clear", "new_search", "day", "policy", "lost"])
def test_revocation_and_lost_navigation_do_not_reissue(booking, reason):
    call, store, clock, ctx, _ = booking
    _, last = collect(booking)
    target = open_request(booking, last)
    if reason == "clear":
        call("article_list_clear", **ctx, batch=target["batch"])
    if reason == "new_search":
        articles.search(call)
    if reason == "day":
        clock[0] += 86400
    if reason == "policy":
        version, policy = store.policy()
        policy["goal"] = "变更授权"
        store.configure(policy, version)
    if reason == "lost":
        attempt = call("article_list_open", **target)["attempt"]
        call("article_list_go", **target, attempt=attempt)
        call("cancel", revision=ctx["revision"], attempt=attempt)
    call("article_list_open", **target, code=400)
    assert not store.objects("source")

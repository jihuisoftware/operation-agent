"""A displayed result and a learned layout allow one confirmed navigation, never a read."""
import json

import pytest

from tests.plugins import test_operations_phone_articles as mobile

articles = mobile.articles
lesson = articles.lesson
PATH = articles.PATH


def search(call, ids=None, links=None):
    status = call("status")
    ctx = dict(session=status["session"], revision=status["revision"])
    result = call("begin", mode="search", keyword="手冲", **ctx)
    ctx["search"] = result["attempt"]
    seen = call("finish", revision=ctx["revision"], attempt=ctx["search"],
                ids=ids or ["post_privateExample", "post_book", "post_tea", "item_tea"],
                links=links or ["plain", "slash", "", "plain"])
    return ctx, seen


def test_current_search_shows_exact_phone_and_library_matches_but_open_never_reads_or_charges(lesson):
    call, store, link = articles.verified(lesson)
    mobile.save(call, link)
    mobile.api(lesson, "receive", **mobile.record(lesson, address=mobile.digest(mobile.ORIGIN + "/post/book/")))
    ctx, seen = search(call)
    assert seen["article_choices"] == [{"index": 0, "saved": True, "shares": 0},
                                       {"index": 1, "saved": False, "shares": 1}]
    for path in ("/post/book", PATH + "/", "/post/tea", "/item/tea", "/post/new", "/post/book/?q=tea"):
        call("article_open", **ctx, path=path, code=400)
    selected = dict(ctx, path="/post/book/")
    ready = call("article_open", **selected)
    assert ready["opening"] == "check_link"
    ref = dict(selected, attempt=ready["attempt"])
    call("article_landed", **ref, code=400)
    call("article_go", **{**ref, "path": PATH}, code=400)
    call("article_observe", **ref, code=400)
    call("article_finish", **ctx, attempt=ref["attempt"], layout="article", digest=articles.digest(PATH), code=400)
    assert call("article_go", **ref)["opening"] == "open_link"
    call("article_go", **ref, code=400)
    call("article_landed", **{**ref, "path": PATH}, code=400)
    result = call("article_landed", **ref)
    assert result["opening"] == "landed" and "preview" not in result
    call("article_landed", **ref, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()
        data = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert not any(text in data for text in ("post_book", "/post/book", "privateExample", "手冲"))
    assert len(store.objects("source")) == 1
    assert articles.inspect_page(call, ctx, "/post/book/", "read")["preview"]


def test_unverified_old_results_control_paths_and_sensitive_slugs_never_receive_a_link_grant(lesson):
    call, _, old = articles.verified(lesson)
    call("article_open", **old, path=PATH, code=400)
    ids = ["post_login", "post_edit", "post_123456", "post_logout", "post_delete"]
    ctx, result = search(call, ids, ["plain"] * len(ids))
    assert not result.get("article_choices")
    for slug in ids:
        call("article_open", **ctx, path="/post/" + slug[5:], code=400)
    ctx, _ = search(call)
    articles.teach(call, ctx, "main")
    call("article_open", **ctx, path=PATH, code=400)
    for name in ("tea", "book"):
        articles.inspect_page(call, ctx, "/post/" + name, "trial", "main")
    call("article_open", **ctx, path=PATH, code=400)


def test_navigation_revocation_between_list_and_dispatch_releases_without_replaying(lesson):
    call, store, _ = articles.verified(lesson)
    ctx, _ = search(call)
    permit = call("article_open", **ctx, path=PATH)
    ref = dict(ctx, path=PATH, attempt=permit["attempt"])
    scope = {k: lesson[2][k] for k in ("site", "account", "epoch")}
    mobile.search_lesson_access.change(store, dict(**scope, action="pause", revision=ctx["revision"], version=1))
    call("article_go", **ref, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert "recent" not in json.loads(db.execute("SELECT data FROM directory.search_lessons").fetchone()[0])


@pytest.mark.parametrize("lost", [False, True])
def test_one_search_cannot_dispatch_a_second_navigation_after_issue(lesson, lost):
    call, _, _ = articles.verified(lesson)
    ctx, _ = search(call)
    start = call("article_open", **ctx, path=PATH)
    request = dict(ctx, path=PATH, attempt=start["attempt"])
    call("article_go", **request)
    if lost:
        call("cancel", revision=ctx["revision"], attempt=start["attempt"])
    else:
        call("article_landed", **request)
    call("article_open", **ctx, path="/post/book/", code=400)
    call("article_open", **ctx, path=PATH, code=400)
    fresh, _ = search(call)
    assert call("article_open", **fresh, path=PATH)["opening"] == "check_link"


@pytest.mark.parametrize("flags", [["plain", "plain"], [1], ["bogus"], "/post/other"])
def test_invalid_link_shape_never_finishes_search(lesson, flags):
    call, _, _ = articles.verified(lesson)
    current = call("status")
    key = call("begin", revision=current["revision"], mode="search", keyword="咖啡")["attempt"]
    call("finish", revision=current["revision"], attempt=key, ids=["post_book"], links=flags, code=400)
    call("cancel", revision=current["revision"], attempt=key)


def test_late_permission_and_changed_topic_settings_cannot_dispatch(lesson, monkeypatch):
    from types import SimpleNamespace
    from plugins.operations import article_navigation

    call, store, _ = articles.verified(lesson)
    ctx, _ = search(call)
    permit = call("article_open", **ctx, path=PATH)
    with monkeypatch.context() as clock:
        clock.setattr(article_navigation, "time", SimpleNamespace(time=lambda: permit["expires"] + 0.01))
        call("article_go", **ctx, path=PATH, attempt=permit["attempt"], code=400)
    call("cancel", revision=ctx["revision"], attempt=permit["attempt"])
    permit = call("article_open", **ctx, path=PATH)
    version, policy = store.policy()
    policy["modules"].update(research=False, industry=True)
    store.configure(policy, version)
    call("article_go", **ctx, path=PATH, attempt=permit["attempt"], code=400)
    call("cancel", revision=ctx["revision"], attempt=permit["attempt"])
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()

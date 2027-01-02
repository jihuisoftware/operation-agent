"""A missing article-save response may be checked, never replayed as a write."""
from contextlib import contextmanager
import json
import time
from types import SimpleNamespace

import pytest

from plugins.operations import article_lessons, login_status, readiness, search_lessons, workspace_broker
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins import test_operations_reading_list as reading

lesson = articles.lesson
booking = reading.booking


def approval(link, preview):
    return dict(**link, path=articles.PATH, preview=preview, title=articles.TITLE, text=articles.TEXT)


def receipt(link, preview):
    return dict(**link, preview=preview, digest=articles.digest(articles.PATH))


def save(call, link):
    preview = articles.inspect_page(call, link, mode="read")["preview"]
    saved = call("article_save", **approval(link, preview))
    return saved["source_id"], receipt(link, preview)


def assert_only_once(store, source):
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM objects WHERE kind='source'").fetchone()[0] == 1
        assert db.execute("SELECT sum(amount) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM source_observations WHERE source_id=?", (source,)).fetchone()[0] == 2
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_only_the_original_committed_preview_has_a_receipt_without_resending_the_article(lesson):
    call, store, link = articles.verified(lesson)
    preview = articles.inspect_page(call, link, mode="read")["preview"]
    query = receipt(link, preview)
    call("article_receipt", **query, code=400)
    saved = call("article_save", **approval(link, preview))
    result = call("article_receipt", **query)
    assert result["source_id"] == saved["source_id"] and result["saved_digest"] == query["digest"]
    assert result["article"]["supports_save_receipt"]
    call("article_save", **approval(link, preview), code=400)
    for changes in (dict(digest="0" * 64), dict(preview="wrong"), dict(search="wrong"), dict(text=articles.TEXT),
                    dict(path=articles.PATH), dict(revision=link["revision"] - 1)):
        call("article_receipt", **{**query, **changes}, code=400)
    with store.connection() as db:
        raw = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        for secret in (articles.TEXT, articles.TITLE, articles.PATH, preview, link["search"]):
            assert secret not in raw and secret not in json.dumps(result, ensure_ascii=False)
    assert_only_once(store, saved["source_id"])


def test_receipt_uses_only_a_read_snapshot(lesson, monkeypatch):
    call, store, link = articles.verified(lesson)
    source, query = save(call, link)
    original = store.connection

    @contextmanager
    def read_only():
        with original() as db:
            db.execute("PRAGMA query_only=ON")
            yield db

    monkeypatch.setattr(store, "connection", read_only)
    body = dict(lesson[2], **query, action="article_receipt")
    assert search_lessons.request(store, body)["source_id"] == source
    assert_only_once(store, source)


@pytest.fixture
def approved(lesson):
    call, store, link = articles.verified(lesson)
    source, query = save(call, link)
    assert call("article_receipt", **query)["source_id"] == source
    return call, store, link, source, query


@pytest.mark.parametrize("change", ["new-preview", "search", "takeover", "login"])
def test_receipt_cannot_follow_a_changed_session(lesson, approved, change):
    call, store, link, source, query = approved
    worker = lesson[2]["worker"]

    def handover():
        readiness.takeover(store, worker, True)
        readiness.takeover(store, worker, False)
        workspace_broker.poll(store.workspace, store.scope["account"], worker, True, read_protocol=2)

    def switch_account():
        for account in ("reader", "another", "reader"):
            login_status.observe(store, dict(worker=worker, platform=lesson[2]["site"],
                                             state="logged_in", account_id=account))

    actions = {"new-preview": lambda: articles.inspect_page(call, link, mode="read"),
               "search": lambda: articles.search(call), "takeover": handover, "login": switch_account}
    actions[change]()
    call("article_receipt", **query, code=400)
    assert_only_once(store, source)


@pytest.mark.parametrize("change", ["policy", "source", "expiry", "private"])
def test_receipt_expires_with_the_original_preview_and_requires_an_intact_public_source(approved, monkeypatch, change):
    call, store, _, source, query = approved
    if change == "policy":
        version, policy = store.policy()
        store.configure({**policy, "goal": "另一次记录"}, version)
    elif change == "expiry":
        monkeypatch.setattr(article_lessons, "time", SimpleNamespace(time=lambda: time.time() + 91))
    else:
        edit = {"text": "内容已改变"} if change == "source" else {"visibility": "private"}
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_patch(data,?) WHERE id=?", (json.dumps(edit), source))
    call("article_receipt", **query, code=400)
    assert_only_once(store, source)


def test_a_new_preview_cannot_attribute_an_old_changed_record_to_a_fresh_observation(lesson):
    call, store, link = articles.verified(lesson)
    source, _ = save(call, link)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.text','另一篇正文') WHERE id=?", (source,))
    preview = articles.inspect_page(call, link, mode="read")["preview"]
    call("article_save", **approval(link, preview), code=400)
    call("article_receipt", **receipt(link, preview), code=400)
    assert_only_once(store, source)


def test_prior_reading_list_receipt_is_scoped_to_the_exact_selection_and_can_be_cleared(booking):
    call, store, _, ctx, _ = booking
    _, last = reading.collect(booking)
    target = reading.open_request(booking, last)
    start = call("article_list_open", **target)
    ref = dict(**target, attempt=start["attempt"])
    call("article_list_go", **ref)
    landed = call("article_list_landed", **ref)
    link = dict(ctx, search=landed["reading"])
    permit = call("article_begin", **link, mode="read", path=articles.PATH, guard_version=1)
    call("article_observe", **link, attempt=permit["attempt"], path=articles.PATH)
    preview = call("article_finish", **link, attempt=permit["attempt"], layout="article",
                   digest=articles.digest(articles.PATH))["preview"]
    saved = call("article_save", **approval(link, preview))
    query = receipt(link, preview)
    assert call("article_receipt", **query)["source_id"] == saved["source_id"]
    call("article_list_clear", **ctx, batch=target["batch"])
    call("article_receipt", **query, code=400)
    assert_only_once(store, saved["source_id"])

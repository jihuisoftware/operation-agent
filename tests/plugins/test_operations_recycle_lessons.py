"""Soft deletion is recoverable. A permanently removed topic keeps only the duplicate fences."""
from datetime import UTC, datetime, timedelta

import pytest

from plugins.operations.recycle import change, expire
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins import test_operations_phone_articles as links
from tests.plugins import test_operations_phone_lessons as phones
from tests.plugins import test_operations_search_lessons as searches
from tests.plugins import test_operations_shared_inbox as inboxes
from tests.plugins.test_operations_article_observations import save
from tests.plugins.test_operations_recycle import move, target

lesson = phones.lesson
article = articles.lesson
inbox = inboxes.inbox


def test_restore_preserves_an_unissued_card_but_the_old_confirmation_is_dead(lesson):
    call, _ = lesson
    params = phones._practice(call)
    store = Workspaces().store()
    before = call("status")
    call("boardPhone", **params)
    receipt = move(store.workspace, **target(store, kind="topic"))
    change(store.workspace, {"action": "restore", "id": receipt})
    current = call("status")
    assert current["board"]["can_cancel"]
    assert current["review"] != before["review"]
    cancel = dict(revision=4, app=params["app"])
    call("boardCancel", 400, review=before["review"], **cancel)
    assert call("boardCancel", **cancel)["board"]["state"] == "ready"


def test_unfinished_teaching_changes_the_delete_preview_and_permanent_removal_keeps_card_exclusivity(lesson):
    call, _ = lesson
    owner = phones._practice(call)
    directory = Workspaces()
    store = directory.store()
    body = target(store, kind="topic")
    before = change(directory, dict(body, action="preview"))
    call("boardPhone", **owner)
    after = change(directory, dict(body, action="preview"))
    assert after["counts"]["pending_phone"] == 1
    assert after["ticket"] != before["ticket"]
    with pytest.raises(ValueError):
        change(directory, dict(body, action="delete", ticket=before["ticket"]))
    receipt = move(directory, **body)
    change(directory, {"action": "purge", "id": receipt, "confirmed": True})
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM phone_lessons").fetchone()
        row, = db.execute("SELECT login,card,saved,device,site,topic,account FROM lesson_board")
        assert tuple(row[:3]) == ("alpha", "q2", None)
        assert not any(row[3:])


def test_a_restored_pending_trial_accepts_only_the_original_handset_receipt(lesson):
    call, _ = lesson
    directory = Workspaces()
    store = directory.store()
    call("bind", revision=0, app=phones.APP, sample=phones.sample())
    call("sample", revision=1, app=phones.APP, sample=phones.sample(1))
    armed = phones.sample(2, phase="armed")
    call("begin", revision=2, app=phones.APP, sample=armed)
    body = target(store, kind="topic")
    assert change(directory, dict(body, action="preview"))["counts"]["pending_phone"] == 1
    receipt = move(directory, **body)
    change(directory, dict(action="restore", id=receipt))
    assert call("recoveries")["pending"][0]["kind"] == "trial"
    call("begin", 400, revision=3, app=phones.APP, sample=armed)
    result = phones.sample(2, phase="receipt", nonce=armed["nonce"])
    call("finish", 400, device="b" * 64, revision=3, app=phones.APP, sample=result)
    assert call("finish", revision=3, app=phones.APP, sample=result)["stage"] == "verified"


@pytest.mark.parametrize("kind", ["topic", "business"])
def test_purge_removes_web_teaching_and_phone_urls_without_reusing_an_event(article, kind):
    call, store, old = articles.setup(article)
    searches._verify(call, call("replace", revision=old["revision"], rule={**searches.RULE, "path": "/find"}))
    link = articles.search(call)
    articles.teach(call, link, "main")
    articles.teach(call, link)
    for path in ("/post/book", "/post/tea"):
        articles.inspect_page(call, link, path, "trial")
    share = links.record(article)
    links.api(article, "receive", **share)
    save(call, link)
    assert links.api(article, "receipt", **share)["state"] == "linked"
    body = target(store, kind=kind)
    if kind == "business":
        del body["topic_id"]
    tables = ("search_lessons", "search_lesson_versions", "article_lesson_versions", "approved_web_articles", "phone_article_refs",
              "phone_article_labels")
    receipt = move(store.workspace, **body)
    with store.workspace.connection() as db:
        for table in tables:
            assert db.execute(f"SELECT 1 FROM {table}").fetchone(), table
    if kind == "business":
        expire(store.workspace, datetime.now(UTC) + timedelta(days=31))
    else:
        change(store.workspace, dict(action="purge", id=receipt, confirmed=True))
    with Workspaces().connection() as db:
        for table in tables:
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone(), table
        assert db.execute("SELECT event FROM retired_article_events").fetchone()[0] == links.digest(share["event"])
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_purge_drops_phone_comment_provenance_but_retains_the_replay_fence(inbox):
    store, send, *_ = inbox
    share = send()
    directory = store.workspace
    receipt = move(directory, **target(store, kind="topic"))
    change(directory, dict(action="purge", id=receipt, confirmed=True))
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM phone_comment_refs").fetchone()
        assert not db.execute("SELECT 1 FROM phone_comment_labels").fetchone()
        assert not db.execute("SELECT 1 FROM phone_comment_counters").fetchone()
        assert db.execute("SELECT ref FROM phone_comment_events").fetchone()[0] == share["id"]


def test_restoring_the_default_topic_does_not_restore_a_displayed_web_confirmation(article):
    call, store, _ = articles.verified(article)
    prior = call("status")
    receipt = move(store.workspace, **target(store, kind="topic"))
    change(store.workspace, dict(action="restore", id=receipt))
    current = call("status")
    assert current["session"] != prior["session"]
    assert current["passes"] == 2 and current["article"]["passes"] == 2


def test_permanent_cleanup_does_not_remove_a_sibling_phone_trial(lesson):
    call, _ = lesson
    call("bind", revision=0, app=phones.APP, sample=phones.sample(0))
    directory = Workspaces()
    scope = directory.store().scope
    other = directory.create("仅删除此主题", business=scope["business_id"])
    key = move(directory, kind="topic", **other)
    change(directory, dict(action="purge", id=key, confirmed=True))
    assert call("status")["stage"] == "one"

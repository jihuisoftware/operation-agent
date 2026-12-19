"""Only confirmed article imports may attach observations to the source the user selected."""
import json

import pytest

from plugins.operations import collection_ledger, source_library, workspace_broker
from plugins.operations.execution.observations import summary
from plugins.operations.policy import local_day
from plugins.operations.recycle import change
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins.test_operations_recycle_materials import remove

lesson = articles.lesson


def save(call, link, *, path=articles.PATH, text=articles.TEXT):
    digest = articles.digest(path, text=text)
    preview = articles.inspect_page(call, link, path, "read", checksum=digest)
    return call("article_save", **link, path=path, preview=preview["preview"],
                title=articles.TITLE, text=text)["source_id"]


def test_each_confirmed_read_belongs_to_its_window_but_a_search_only_counts_once(lesson):
    call, store, link = articles.verified(lesson)
    key = save(call, link)
    assert save(call, link) == key
    articles.inspect_page(call, link, mode="read")
    first = source_library.detail(store, key)["web_observations"]
    assert (first["windows"], first["reads"], first["searches"]) == (1, 2, 1)
    lesson[2]["worker"] = "window-b"
    workspace_broker.poll(store.workspace, store.scope["account"], "window-b", True, read_protocol=2)
    other = articles.search(call)
    assert save(call, other) == key
    history = source_library.detail(store, key)["web_observations"]
    assert history["windows"] == 2 and history["reads"] == 3 and history["searches"] == 2
    assert [(r["operation"], r["window"]) for r in history["recent"]] == [
        ("read", 2), ("search", 2), ("read", 1), ("read", 1), ("search", 1)]
    assert all(secret not in json.dumps(history) for secret in (
        "foreground", "window-b", "post_book", "session", link["search"], other["search"], "worker", "endpoint"))
    assert len(store.objects("source")) == 1
    assert collection_ledger.budget(store, local_day(store.policy()[1])) == 1


def test_same_title_and_body_on_two_urls_and_a_new_revision_retain_distinct_evidence(lesson):
    call, store, link = articles.verified(lesson)
    a = save(call, link)
    b = save(call, link, path="/post/book")
    c = save(call, link, text=articles.TEXT + "这次调整了用量。")
    assert len({a, b, c}) == 3
    for identity in (a, b, c):
        history = source_library.detail(store, identity)["web_observations"]
        assert history["reads"] == history["searches"] == history["windows"] == 1
    assert source_library.detail(store, a)["text"] == articles.TEXT


def test_recycling_does_not_destroy_provenance_until_purge(lesson):
    call, store, link = articles.verified(lesson)
    key = save(call, link)
    before = source_library.detail(store, key)["web_observations"]
    recycled = remove(store, "source", [key])
    with pytest.raises(ValueError):
        source_library.detail(store, key)
    change(store.workspace, {"action": "restore", "id": recycled})
    assert source_library.detail(store, key)["web_observations"] == before
    recycled = remove(store, "source", [key])
    change(store.workspace, {"action": "purge", "confirmed": True, "id": recycled})
    with store.connection() as db:
        assert summary(db, key) is None

"""Reusing a verified article layout never revives the old search, sample or read permission."""
import json

import pytest

from tests.plugins import test_operations_article_lessons as articles

lesson = articles.lesson


def change(call, link, layout, passes):
    articles.teach(call, link, layout)
    for name in ("book", "tea")[:passes]:
        articles.inspect_page(call, link, "/post/" + name, "trial", layout)


def manage(call, link, action="article_history", **fields):
    return call(action, session=link["session"], revision=link["revision"], **fields)


def test_revert_to_an_older_verified_layout_keeps_intermediate_versions_private_and_requires_fresh_trials(lesson):
    call, store, link = articles.verified(lesson)
    articles.inspect_page(call, link, mode="read", layout="changed", checksum="")
    change(call, link, "main", 1)
    change(call, link, "article-body", 2)
    change(call, link, "main", 2)
    preview = articles.inspect_page(call, link, mode="read", layout="main")
    snapshot = manage(call, link)
    assert snapshot["revision"] == link["revision"] and snapshot["article"]["version"] == 4
    history = snapshot["article_history"]
    assert [(r["version"], r["rule"]["layout"], r["passes"]) for r in history] == [
        (3, "article-body", 2), (2, "main", 1), (1, "article", 2)]
    assert history[-1]["blocked"] and history[-1]["verified_at"]
    assert not any(word in json.dumps(history, ensure_ascii=False) for word in
                   ("examples", "salt", articles.TITLE, articles.PATH, link["search"], preview["preview"]))
    for invalid in (True, "1", 0, 2, 4, 200, 2**64):
        manage(call, link, "article_revert", version=invalid, code=400)
    restored = manage(call, link, "article_revert", version=1)
    assert restored["article"]["rule"] == {"route": "post", "layout": "article"}
    assert restored["article"]["restored_from"] == 1 and restored["article"]["version"] == 5
    assert restored["article"]["passes"] == 0 and not restored["article"].get("blocked")
    manage(call, link, "article_revert", version=3, code=400)
    link["revision"] = restored["revision"]
    call("article_save", code=400, **link, path=articles.PATH, title=articles.TITLE, text=articles.TEXT,
         preview=preview["preview"])
    call("article_begin", code=400, **link, mode="trial", path="/post/book")
    fresh = articles.search(call)
    call("article_begin", code=400, **fresh, mode="read", path=articles.PATH)
    articles.inspect_page(call, fresh, "/post/book", "trial")
    call("article_begin", code=400, **fresh, mode="trial", path="/post/book")
    articles.inspect_page(call, fresh, "/post/tea", "trial")
    assert articles.inspect_page(call, fresh, mode="read")["preview"]
    assert not store.objects("source")
    back = manage(call, fresh, "article_revert", version=3)
    assert back["article"]["protocol"] == 2 and back["article"]["passes"] == 0
    fresh["revision"] = back["revision"]
    assert manage(call, fresh)["article_history"][0]["restored_from"] == 1


@pytest.mark.parametrize("remove", ["article_forget", "replace", "disable"])
def test_history_cannot_replace_active_lease_or_survive_removing_its_parent(lesson, remove):
    call, store, link = articles.verified(lesson)
    change(call, link, "main", 2)
    permit = call("article_begin", **link, mode="read", path=articles.PATH)
    assert manage(call, link)["article_history"][0]["version"] == 1
    manage(call, link, "article_revert", version=1, code=400)
    call("article_finish", **link, attempt=permit["attempt"], layout="main", digest=articles.digest(articles.PATH))
    if remove == "disable":
        call(remove, revision=link["revision"])
    elif remove == "replace":
        manage(call, link, remove, rule=articles.searches.RULE)
    else:
        result = manage(call, link, remove)
        link["revision"] = result["revision"]
        assert manage(call, link)["article_history"] == []
        manage(call, link, "article_revert", version=1, code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.article_lesson_versions").fetchone()
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()

"""An article demonstration is a proposal, never permission to save a changed layout."""
import time
from types import SimpleNamespace

import pytest

from plugins.operations import article_lessons, login_status
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins.test_operations_article_receipt import save
from tests.plugins.test_operations_recycle_materials import remove

lesson = articles.lesson
PATH = articles.PATH


def finish(call, link, permit, layout="article"):
    attempt = permit["attempt"]
    observed = call("article_observe", **link, path=PATH, attempt=attempt)
    assert observed["phase"] == "observe" and observed["mode"] == "teach"
    assert observed["expires"] == permit["expires"]
    return call("article_finish", **link, attempt=attempt, layout=layout, digest="")


def proposal(call, link, layout="article"):
    ready = call("article_propose", **link, path=PATH)
    assert ready["mode"] == "teach" and ready["phase"] == "ready"
    response = finish(call, link, ready, layout)
    assert response["article"]["supports_layout_recheck"] and not response.get("preview")
    return dict(**link, path=PATH, layout=layout, candidate=response["candidate"])


def no_effects(store):
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.account_leases").fetchone()
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges").fetchone()
        assert not db.execute("SELECT 1 FROM objects WHERE kind='source'").fetchone()


def test_a_link_blocked_after_the_original_demonstration_cannot_replace_the_rule(lesson):
    call, store, link = articles.verified(lesson)
    source, _ = save(call, link)
    candidate = articles.inspect_page(call, link, mode="teach", layout="main")
    remove(store, "source", [source], block=True)
    call("article_adopt", **link, path=PATH, layout="main", candidate=candidate["candidate"], code=400)
    assert call("status")["article"]["rule"]["layout"] == "article"


def test_confirmation_is_one_use_and_rechecks_the_same_path_layout_and_scope(lesson):
    call, store, link = articles.setup(lesson)
    first = proposal(call, link)
    call("article_adopt", **first, code=400)
    for change in [dict(layout="main"), dict(path="/post/book"), dict(candidate="other"), dict(text=articles.TEXT)]:
        call("article_recheck", **{**first, **change}, code=400)
    permit = call("article_recheck", **first)
    call("article_finish", **link, attempt=permit["attempt"], layout="article", digest="", code=400)
    current = finish(call, link, permit)
    assert current["candidate"] != first["candidate"] and not current.get("preview")
    call("article_adopt", **first, code=400)
    second = dict(first, candidate=current["candidate"])
    call("article_recheck", **second, code=400)
    accepted = call("article_adopt", **second)
    assert accepted["article"]["passes"] == 0 and accepted["article"]["rule"]["layout"] == "article"
    call("article_adopt", **second, code=400)
    link.update(revision=accepted["revision"])
    call("article_begin", **link, path=PATH, mode="trial", code=400)
    call("article_begin", **link, path=PATH, mode="read", code=400)
    for path in ["/post/book", "/post/tea"]:
        articles.inspect_page(call, link, path, "trial")
    assert call("status")["article"]["passes"] == 2
    with store.connection() as db:
        raw = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        for secret in (PATH, articles.TEXT, articles.TITLE, first["candidate"], second["candidate"]):
            assert secret not in raw
    no_effects(store)


@pytest.mark.parametrize("actual", ["main", "changed"])
def test_same_url_layout_change_consumes_only_the_proposal_and_preserves_verified_history(lesson, actual):
    call, store, link = articles.verified(lesson)
    before = call("status")
    proposed = proposal(call, link, "article-body")
    permit = call("article_recheck", **proposed)
    outcome = finish(call, link, permit, actual)
    assert outcome["layout_changed"] and not outcome.get("candidate") and not outcome.get("preview")
    assert outcome["revision"] == before["revision"] and outcome["article"] == before["article"]
    call("article_recheck", **proposed, code=400)
    call("article_adopt", **proposed, code=400)
    assert not call("article_history", revision=link["revision"], session=link["session"])["article_history"]
    no_effects(store)


def test_recheck_cannot_renew_the_original_ninety_second_decision(lesson, monkeypatch):
    call, store, link = articles.setup(lesson)
    proposed = proposal(call, link)
    wall = time.time()
    clock = SimpleNamespace(time=lambda: wall + 89)
    monkeypatch.setattr(article_lessons, "time", clock)
    permit = call("article_recheck", **proposed)
    assert permit["expires"] <= wall + 90
    checked = finish(call, link, permit)
    clock.time = lambda: wall + 91
    call("article_adopt", **{**proposed, "candidate": checked["candidate"]}, code=400)
    assert not call("status")["article"].get("rule")
    no_effects(store)


def test_site_login_switch_during_recheck_clears_the_lease_and_leaves_the_original_usable(lesson):
    call, store, link = articles.verified(lesson)
    proposed = proposal(call, link, "main")
    step = call("article_recheck", **proposed)
    for user in ("reader", "other", "reader"):
        login_status.observe(store, dict(worker=lesson[2]["worker"], platform=lesson[2]["site"],
                                         state="logged_in", account_id=user))
    call("article_observe", **link, attempt=step["attempt"], path=PATH, code=400)
    call("article_adopt", **proposed, code=400)
    original = call("status")["article"]
    assert original["passes"] == 2 and original["rule"]["layout"] == "article"
    no_effects(store)

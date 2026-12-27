"""Find an older public draft without sending its text or bypassing the ordinary handoff."""
import json

from plugins.operations import web_automation
from tests.plugins import test_operations_web_draft_lessons as drafts

lesson = drafts.lesson
LIMITS = {"title": 100, "body": -1}


def lookup(call, prior, title="", before=0, **extra):
    return call("lookup", prior=prior, query=title, before=before, **extra)


def test_lookup_filters_before_paging_and_preserves_the_held_review(lesson):
    store, call, _, _ = lesson
    store.put("content", {"title": "茶_100%纯", "body": "不应返回原文"})
    for index in range(10):
        store.put("content", {"title": f"茶_100%Tea{index}", "body": "不应返回原文"})
    for extra in ({"debug_id": "d"}, {"visibility": "private"}, {"body": "验证码"}, {"title": "茶X1001"}):
        store.put("content", {"title": "茶_100%保密", "body": "不应返回原文", **extra})
    old = store.put("content", {"title": "茶_100%旧稿", "body": "不应返回原文"})
    store.put("content", {"title": "不匹配", "body": "茶_100%", "parent_content_id": old, "revision_index": 1})
    pending = store.put("content", {"title": "茶_100%排期", "body": "不应返回原文"})
    store.put("content_release", {"state": "scheduled"}, "content-release:" + pending)
    lookup(call, call(), code=400)
    _, current, _ = drafts._verified_draft(store, call)
    page = lookup(call, current, "茶_100%")
    assert [row["title"] for row in page["drafts"]] == [f"茶_100%Tea{i}" for i in reversed(range(10))]
    assert "不应返回原文" not in json.dumps(page, ensure_ascii=False)
    assert page["review"] == current["review"] and page["issued"] == current["issued"]
    store.put("content", {"title": "茶_100%新稿", "body": "新增"})
    older = lookup(call, page, "茶_100%", page["next_before"])
    assert [row["title"] for row in older["drafts"]] == ["茶_100%纯"]
    assert older["next_before"] is None
    assert len(lookup(call, page, "tea")["drafts"]) == 10
    assert lookup(call, page, "不应返回")["drafts"] == []
    for query, before in (("验证码", 0), ("a" * 201, 0), ([], 0), ("", -1), ("茶", True), ("", 2**63)):
        lookup(call, page, query, before, code=400)
    lookup(call, page, "茶", issued=page["issued"] - 100, code=400)
    lookup(call, page, "茶", principal=web_automation.digest("other"), code=400)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_previews UNION ALL "
                              "SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM commands").fetchone()


def test_older_draft_can_be_filled_once_only_after_preview_and_source_checks(lesson):
    store, call, _, _ = lesson
    _, recent, _ = drafts._verified_draft(store, call)
    for index in range(12):
        store.put("content", dict(title=f"新稿{index}", body="后来写的稿件"))
    assert "茶🍵" not in [item["title"] for item in call("compare", prior=recent)["drafts"]]
    page = lookup(call, recent, "茶")
    choice = dict(option=page["drafts"][0]["option"], limits=LIMITS)
    assert "早春" not in json.dumps(page, ensure_ascii=False)
    call("preview", prior=page, code=400, **dict(choice, limits=dict(LIMITS, title=2)))
    call("preview", prior=page, code=400, **dict(choice, option=choice["option"] + "1"))
    call("preview", sample=4, prior=call(sample=4), code=400, **choice)
    preview = call("preview", prior=page, **choice)
    assert preview["body"] == "早春\n记录"
    consent = dict(choice, accept_autosave=True, ticket=preview["ticket"])
    call("fill", prior=page, code=400, **dict(consent, accept_autosave=False))
    grant = call("fill", prior=page, **consent)
    call("fill", prior=page, code=400, **consent)
    assert lookup(call, page, "茶")["drafts"][0]["transfer"] == "uncertain"
    call("record", prior=page, attempt=grant["attempt"])
    item = lookup(call, page, "茶")["drafts"][0]
    assert item["transfer"] == "filled" and "option" not in item
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()


def test_source_missing_or_draft_changed_since_search_never_grants_a_transfer(lesson):
    store, call, _, _ = lesson
    key, current, _ = drafts._verified_draft(store, call)
    store.put("content", dict(title="缺少来源", body="待核实", source_ids=[]))
    missing = lookup(call, current, "缺少")["drafts"][0]
    call("preview", prior=current, option=missing["option"], limits=LIMITS, code=400)
    row = lookup(call, current, "茶")["drafts"][0]
    choice = dict(option=row["option"], limits=LIMITS)
    preview = call("preview", prior=current, **choice)
    store.put("content_release", {"state": "scheduled"}, "content-release:" + key)
    call("fill", prior=current, ticket=preview["ticket"], accept_autosave=True, code=400, **choice)
    assert not lookup(call, current, "茶")["drafts"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone()


def test_same_title_edit_does_not_redirect_a_choice_to_different_text(lesson):
    store, call, _, _ = lesson
    key, prior, _ = drafts._verified_draft(store, call)
    page = lookup(call, prior)
    original = page["drafts"][0]["option"]
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data, '$.body', ?) WHERE id=?", ("换过的正文", key))
    call("preview", prior=page, option=original, limits=LIMITS, code=400)
    revised = lookup(call, page)["drafts"][0]
    assert revised["option"] != original
    assert call("preview", prior=page, option=revised["option"], limits=LIMITS)["body"] == "换过的正文"
    sample = call(rule=drafts.OTHER)
    call("verify", rule=drafts.OTHER, prior=sample)
    lookup(call, page, code=400)

def test_first_page_does_not_sort_the_entire_library_when_many_titles_match(lesson, record_property):
    from plugins.operations import web_draft_lookup

    store, _, _, _ = lesson
    with store.connection() as db:
        def measure(query):
            steps = 0

            def count():
                nonlocal steps
                steps += 1

            request = dict(query=query, before=0, review="held")
            db.set_progress_handler(count, 1)
            try:
                result = web_draft_lookup.page(db, store.scope["id"], ("https://draft.example", "author"), request)
            finally:
                db.set_progress_handler(None, 0)
            return result, steps

        def article(index):
            title = "近稿" if index >= 3000 else "旧稿"
            return (str(index), json.dumps(dict(title=title + str(index), body="春天泡茶的记录")))

        db.executemany("INSERT INTO objects VALUES (?,'content',?,'2026-10-24')", map(article, range(3011)))
        focused, narrow = measure("近稿")
        first, broad = measure("")
        assert len(first["drafts"]) == 10 and first["next_before"] and first == focused
        record_property("sqlite_vm_steps", json.dumps(dict(narrow=narrow, broad=broad)))
        assert broad <= 2 * narrow, (narrow, broad)

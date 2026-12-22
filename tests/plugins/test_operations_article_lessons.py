"""A verified search is a prerequisite, never permission to read or save an article."""
import hashlib
import json

import pytest

from plugins.operations import search_lesson_access, source_library
from plugins.operations.policy import local_day
from tests.plugins import test_operations_search_lessons as searches

lesson = searches.lesson
TITLE = "一篇公开的手冲指南"
TEXT = "冲泡前请准备滤杯和滤纸。水温和研磨粗细会影响风味，建议记录每次尝试。"
PATH = "/post/privateExample"


def search(call, **replace):
    status = call("status")
    begin = call("begin", revision=status["revision"], mode="search", keyword="花茶")
    result = call("finish", revision=status["revision"], attempt=begin["attempt"],
                  ids=replace.get("ids", ["post_privateExample", "post_book", "post_tea", "item_tea"]))
    return {"session": result["session"], "revision": result["revision"], "search": begin["attempt"]}


def setup(lesson):
    call, directory, *_ = lesson
    store = directory.store()
    version, policy = store.policy()
    policy.update(enabled=True, goal="核实信息", topic="茶")
    policy["modules"]["research"] = True
    store.configure(policy, version)
    searches._verify(call, call("save", revision=0, rule=searches.RULE))
    return call, store, search(call)


def digest(path, title=TITLE, text=TEXT):
    raw = json.dumps([path, title, text], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def inspect_page(call, link, path=PATH, mode="teach", layout="article", checksum=None):
    permit = call("article_begin", **link, mode=mode, path=path)
    assert permit["expires"] and permit["mode"] == mode
    result = call("article_finish", **link, attempt=permit["attempt"], layout=layout,
                  digest=checksum if checksum is not None else digest(path) if mode == "read" else "")
    link["revision"] = result["revision"]
    return result


def teach(call, link, layout="article"):
    demo = inspect_page(call, link, layout=layout)
    result = call("article_adopt", **link, candidate=demo["candidate"], path=PATH, layout=layout)
    link["revision"] = result["revision"]
    return result


def verified(lesson):
    call, store, link = setup(lesson)
    teach(call, link)
    for path in ("/post/book", "/post/tea"):
        result = inspect_page(call, link, path, "trial")
    assert result["article"]["passes"] == 2
    return call, store, link


@pytest.mark.parametrize("layout", [
    "article-header", "article-title-body", "main-header", "main-title-body", "main-header-body",
])
def test_distinct_header_and_body_positions_need_new_trials_and_survive_history(lesson, layout):
    call, store, link = verified(lesson)
    assert layout in call("status")["article"]["layouts"]
    frozen = inspect_page(call, link, mode="read", layout="changed", checksum="")
    assert frozen["article"]["blocked"] and "preview" not in frozen
    link = search(call)
    state = teach(call, link, layout)["article"]
    assert state["protocol"] == 3 and state["rule"] == {"layout": layout, "route": "post"}
    inspect_page(call, link, "/post/book", "trial", layout)
    call("article_begin", code=400, **link, mode="read", path=PATH)
    inspect_page(call, link, "/post/tea", "trial", layout)
    preview = inspect_page(call, link, mode="read", layout=layout)
    assert preview["preview"] and not store.objects("source")
    manage = dict(session=link["session"], revision=link["revision"])
    prior = call("article_restore", **manage)
    assert prior["article"]["protocol"] == 1 and prior["article"]["passes"] == 0
    manage["revision"] = prior["revision"]
    restored = call("article_revert", version=2, **manage)["article"]
    assert restored["protocol"] == 3 and restored["rule"] == state["rule"] and restored["passes"] == 0


def test_structured_body_must_be_relearned_and_rollback_requires_new_trials(lesson):
    call, store, link = verified(lesson)
    frozen = inspect_page(call, link, mode="read", layout="changed", checksum="")
    assert frozen["article"]["blocked"] and "preview" not in frozen
    link = search(call)
    adopted = teach(call, link, "article-body")
    assert adopted["article"]["protocol"] == 2
    assert adopted["article"]["passes"] == 0
    call("article_begin", code=400, **link, mode="read", path=PATH)
    for path in ("/post/book", "/post/tea"):
        inspect_page(call, link, path, "trial", "article-body")
    preview = inspect_page(call, link, mode="read", layout="article-body")
    assert preview["preview"] and not store.objects("source")
    restored = call("article_restore", session=link["session"], revision=link["revision"])
    assert restored["article"]["rule"]["layout"] == "article"
    assert restored["article"]["protocol"] == 1 and restored["article"]["passes"] == 0
    call("article_save", code=400, **link, path=PATH, title=TITLE, text=TEXT, preview=preview["preview"])
    assert not store.objects("source")


def test_new_site_needs_distinct_manual_demonstration_and_trials_before_reading(lesson):
    call, store, link = setup(lesson)
    call("article_begin", code=400, **link, mode="read", path=PATH)
    demo = inspect_page(call, link)
    call("article_adopt", code=400, **link, candidate=demo["candidate"], path=PATH, layout="main")
    accepted = call("article_adopt", **link, candidate=demo["candidate"], path=PATH, layout="article")
    link["revision"] = accepted["revision"]
    assert accepted["article"]["rule"] == {"route": "post", "layout": "article"}
    for path in (PATH, "/item/tea", "/post/other"):
        call("article_begin", code=400, **link, path=path, mode="trial")
    first = inspect_page(call, link, "/post/book", "trial")
    assert first["article"]["passes"] == 1
    call("article_begin", code=400, **link, path="/post/book/", mode="trial")
    call("article_begin", code=400, **link, path="/post/tea", mode="read")
    second = inspect_page(call, link, "/post/tea", "trial")
    assert second["article"]["passes"] == 2
    assert not store.objects("source")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
        data = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        assert all(value not in data for value in ("privateExample", "post_book", "花茶", TITLE, TEXT))


@pytest.mark.parametrize("path", ["/post/other", "/dm/privateExample", "/post/privateExample?token=foo",
                                 "//evil.org/post/privateExample", "/post/%61", "/post/privateExample#secret"])
def test_only_result_identifiers_from_the_last_search_are_eligible(lesson, path):
    call, _, link = setup(lesson)
    call("article_begin", **link, mode="teach", path=path, code=400)
    search(call, ids=["post_book"])
    call("article_begin", **link, mode="teach", path=PATH, code=400)


def test_pending_article_is_not_a_search_attempt_and_stop_is_terminal(lesson):
    call, store, link = setup(lesson)
    permit = call("article_begin", **link, path=PATH, mode="teach")
    token = permit["attempt"]
    call("finish", revision=link["revision"], attempt=token, ids=["post_book"], code=400)
    call("article_finish", **link, attempt=token, layout="article", digest="", text=TEXT, code=400)
    call("cancel", revision=link["revision"], attempt=token)
    call("article_finish", **link, attempt=token, layout="article", digest="", code=400)
    with store.workspace.connection() as db:
        assert not db.execute("SELECT * FROM account_leases").fetchall()


def test_article_wait_cannot_finish_or_switch_pages_before_its_single_observation(lesson):
    call, store, link = verified(lesson)
    ready = call("article_begin", **link, mode="read", path=PATH, guard_version=1)
    assert ready["phase"] == "ready" and ready["article"]["wait_for_body"] is True
    attempt = ready["attempt"]
    body = dict(**link, attempt=attempt)
    call("article_finish", **body, layout="changed", digest="", code=400)
    call("article_finish", **body, layout="article", digest=digest(PATH), code=400)
    call("gate", revision=link["revision"], attempt=attempt, phase="observe", code=400)
    call("article_observe", **body, path="/post/book", code=400)
    observed = call("article_observe", **body, path=PATH)
    assert observed["attempt"] == attempt and observed["phase"] == "observe"
    assert observed["expires"] == ready["expires"]
    call("article_observe", **body, path=PATH, code=400)
    assert call("article_finish", **body, layout="article", digest=digest(PATH))["preview"]
    assert not store.objects("source")


@pytest.mark.parametrize("observed", [False, True])
def test_article_lease_is_not_a_client_attempt_and_cancellation_releases_the_account(lesson, observed):
    from plugins.operations.search_lesson_quality import live_lease

    call, store, link = verified(lesson)
    ready = call("article_begin", **link, mode="read", path=PATH, guard_version=1)
    attempt = ready["attempt"]
    with store.connection() as db:
        _, lease, _ = live_lease(store, db)
    assert lease not in json.dumps(ready)
    call("article_observe", **link, path=PATH, attempt=lease, code=400)
    if observed:
        grant = call("article_observe", **link, path=PATH, attempt=attempt)
        assert grant["attempt"] == attempt and lease not in json.dumps(grant)
    call("article_finish", **link, attempt=lease, layout="article", digest=digest(PATH), code=400)
    call("cancel", revision=link["revision"], attempt=lease, code=400)
    call("cancel", revision=link["revision"], attempt=attempt)
    with store.connection() as db:
        assert live_lease(store, db) is None
    call("article_finish", **link, attempt=attempt, layout="article", digest=digest(PATH), code=400)
    assert inspect_page(call, link, mode="read")["preview"]
    assert not store.objects("source")


def test_switching_topic_keeps_only_one_cleanup_for_the_prepared_article(lesson):
    _, directory, _, client, base, scope = lesson
    call, store, link = verified(lesson)
    other = directory.create("另一个主题", business=scope["business_id"])
    attempt = call("article_begin", **link, mode="read", path=PATH, guard_version=1)["attempt"]
    client.put(base + "/selection", json=other).raise_for_status()
    call("cancel", revision=link["revision"], attempt=attempt)
    call("cancel", revision=link["revision"], attempt=attempt, code=400)
    client.put(base + "/selection", json=scope).raise_for_status()
    call("article_observe", **link, path=PATH, attempt=attempt, code=400)
    assert not store.objects("source")


def test_forgetting_a_rule_during_article_loading_revokes_its_read(lesson):
    call, store, link = verified(lesson)
    ready = call("article_begin", **link, mode="read", path=PATH, guard_version=1)
    removed = call("article_forget", session=link["session"], revision=link["revision"])
    link["revision"] = removed["revision"]
    call("article_observe", **link, path=PATH, attempt=ready["attempt"], code=400)
    assert not store.objects("source")


def test_preview_is_local_until_explicit_save_and_cannot_be_repurposed(lesson):
    call, store, link = verified(lesson)
    result = inspect_page(call, link, PATH, "read")
    body = dict(**link, preview=result["preview"], path=PATH, title=TITLE, text=TEXT)
    assert not store.objects("source")
    for edits in ({"text": TEXT + "已修改"}, {"path": "/post/tea"}, {"title": TITLE + "。"}, {"secret": "x"}):
        call("article_save", **{**body, **edits}, code=400)
    assert not store.objects("source")
    saved = call("article_save", **body)
    call("article_save", **body, code=400)
    row, = store.objects("source")
    assert row["id"] == saved["source_id"] and row["url"] == "https://public.example.org" + PATH
    assert row["title"] == TITLE and row["text"] == TEXT and row["scope_topic"] == "茶"
    policy = store.policy()[1]
    assert source_library.available_sources(store, policy, local_day(policy))[0]["id"] == row["id"]
    preview = inspect_page(call, link, PATH, "read")
    assert call("article_save", **{**body, "preview": preview["preview"]})["source_id"] == row["id"]
    assert len(store.objects("source")) == 1


def test_parent_pause_and_resume_never_restore_a_preview_or_detail_lease(lesson):
    call, store, link = verified(lesson)
    result = inspect_page(call, link, PATH, "read")
    from plugins.operations import search_lessons
    item, = search_lessons.catalog(store)["items"]
    assert item["article"] == {"version": 1, "passes": 2}
    assert all(value not in str(item) for value in ("post_privateExample", "post_book", result["preview"], TITLE))
    assert "article" not in item["template"]
    scope = {k: lesson[2][k] for k in ("site", "account", "epoch")}
    for action in ("pause", "resume"):
        search_lesson_access.change(store, dict(**scope, action=action, revision=link["revision"], version=1))
        link["revision"] += 1
    call("article_save", code=400, **link, preview=result["preview"], title=TITLE, text=TEXT, path=PATH)
    call("article_begin", code=400, **link, mode="read", path=PATH)
    assert not store.objects("source")


def test_layout_drift_freezes_only_the_article_and_restoring_needs_two_new_trials(lesson):
    call, _, link = verified(lesson)
    changed = inspect_page(call, link, PATH, "read", "changed", "")
    assert changed["article"]["blocked"] and changed["passes"] == 2 and "preview" not in changed
    call("article_begin", **link, path=PATH, mode="read", code=400)
    link = search(call)
    revised = teach(call, link, "main")
    assert revised["article"]["version"] == 2 and revised["article"]["passes"] == 0
    restored = call("article_restore", session=link["session"], revision=link["revision"])
    assert restored["article"]["rule"]["layout"] == "article"
    assert restored["article"]["passes"] == 0 and restored["article"]["version"] == 3
    forgotten = call("article_forget", session=link["session"], revision=restored["revision"])
    assert not forgotten["article"].get("rule") and forgotten["passes"] == 2


def test_forgetting_an_article_revokes_its_inflight_read_and_keeps_search(lesson):
    call, store, link = verified(lesson)
    before = call("article_begin", **link, path=PATH, mode="read")
    removed = call("article_forget", session=link["session"], revision=link["revision"])
    assert removed["passes"] == 2 and not removed["article"].get("rule")
    call("article_finish", code=400, **link, attempt=before["attempt"], layout="article", digest=digest(PATH))
    with store.workspace.connection() as db:
        assert not db.execute("SELECT 1 FROM account_leases").fetchone()
    assert search(call)


def test_first_login_observation_invalidates_prior_search_but_an_unchanged_heartbeat_does_not(lesson):
    from plugins.operations import login_status

    call, store, link = verified(lesson)
    old = inspect_page(call, link, PATH, "read")
    observation = {"worker": lesson[2]["worker"], "platform": "xiaohongshu", "state": "unknown", "account_id": ""}
    login_status.observe(store, observation)
    call("article_save", code=400, **link, path=PATH, preview=old["preview"], title=TITLE, text=TEXT)
    call("article_begin", code=400, **link, path=PATH, mode="read")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='source'").fetchone()
    assert not store.objects("source")
    current = search(call)
    preview = inspect_page(call, current, PATH, "read")
    login_status.observe(store, observation)
    saved = call("article_save", **current, path=PATH, preview=preview["preview"], title=TITLE, text=TEXT)
    assert [row["id"] for row in store.objects("source")] == [saved["source_id"]]


def test_confirming_after_policy_restore_discards_the_preview(lesson):
    call, store, link = verified(lesson)
    preview = inspect_page(call, link, PATH, "read")["preview"]
    version, policy = store.policy()
    store.configure({**policy, "paused": True}, version)
    store.configure(policy, version + 1)
    call("article_save", code=400, **link, preview=preview, title=TITLE, text=TEXT, path=PATH)
    assert not store.objects("source")


def test_rejected_private_content_and_new_approvals_share_the_topic_read_budget(lesson):
    call, store, _ = verified(lesson)
    version, policy = store.policy()
    policy["limits"]["source"] = 1
    store.configure(policy, version)
    link = search(call)
    for path, text, code in [(PATH, TEXT + " 验证码 123456", 400), (PATH, TEXT, 200),
                             ("/post/book", TEXT + "另一篇", 400)]:
        preview = inspect_page(call, link, path, "read", checksum=digest(path, text=text))["preview"]
        call("article_save", code=code, **link, preview=preview, title=TITLE, text=text, path=path)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
        assert not db.execute("SELECT 1 FROM objects WHERE kind='source' AND json_extract(data,'$.text') LIKE '%123456%'").fetchone()
    assert len(store.objects("source")) == 1

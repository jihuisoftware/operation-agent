"""Opt-in correlation of public addresses. A phone share cannot supply prose or authorize a fetch."""
from hashlib import sha256
import json
from uuid import uuid4

import pytest

from plugins.operations import search_lesson_access, source_library
from plugins.operations.recycle import change
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins.test_operations_article_observations import save
from tests.plugins.test_operations_recycle_materials import remove

lesson = articles.lesson
ORIGIN = "https://public.example.org"


def digest(text):
    return sha256(text.encode()).hexdigest()


def api(lesson, action="list", code=200, **values):
    _, _, context, client, base, scope = lesson
    body = {"action": action, "account": context["account"], "epoch": context["epoch"], **values}
    if action in ("prepare", "receive", "receipt"):
        body.setdefault("site", context["site"])
    response = client.post(base + "/phone-articles", params=scope, json=body)
    assert response.status_code == code, response.text
    return response.json()


def record(lesson, **values):
    grant = api(lesson, "prepare")
    assert grant["origin"] == ORIGIN and grant["route"] == "post"
    return {"binding": grant["binding"], "review": grant["review"], "event": str(uuid4()), "device": "b" * 64,
            "origin": digest(ORIGIN), "route": "post", "address": digest(ORIGIN + articles.PATH), **values}


@pytest.mark.parametrize("route", ["ja/post", "ja/community/posts", "library/guides", "articles"])
def test_same_article_number_in_another_language_never_confirms_or_links(lesson, route):
    call, store, _ = articles.setup(lesson)
    prefix = route.replace("/", "-") + "_"
    link = articles.search(call, ids=[prefix + item for item in ("demo", "book", "tea")] + ["ko-post_book", "post_tea"])
    path = f"/{route}/demo"
    for invalid in ("/ko/post/demo", "/post/demo", "/dm/post/demo", "/ja/forum/posts/demo",
                    path + "?token=secret", "/ja/../post/demo", "/library/messages/demo"):
        call("article_begin", **link, mode="teach", path=invalid, code=400)
    candidate = articles.inspect_page(call, link, path)
    saved = call("article_adopt", **link, candidate=candidate["candidate"], path=path, layout="article")
    link["revision"] = saved["revision"]
    assert saved["article"]["rule"]["route"] == route
    for other in ("/ko/post/book", "/post/tea"):
        call("article_begin", **link, mode="trial", path=other, code=400)
    for item in ("book", "tea"):
        articles.inspect_page(call, link, f"/{route}/" + item, mode="trial")
    grant = api(lesson, "prepare")
    assert grant["route"] == route
    body = {"event": str(uuid4()), "binding": grant["binding"], "review": grant["review"], "origin": digest(ORIGIN),
            "address": digest(ORIGIN + path), "device": "c" * 64, "route": grant["route"]}
    api(lesson, "receive", code=400, **{**body, "route": "ko/post"})
    assert api(lesson, "receive", **body)["state"] == "waiting"
    preview = articles.inspect_page(call, link, path, mode="read")
    result = call("article_save", **link, path=path, preview=preview["preview"], title=articles.TITLE, text=articles.TEXT)
    assert api(lesson, "receive", **body)["state"] == "linked"
    item = source_library.detail(store, result["source_id"])
    assert item["phone_links"]["shares"] == 1
    assert store.objects("source")[0]["url"] == ORIGIN + path


def test_article_collections_keep_long_identifiers_separate_from_navigation_and_actions(lesson):
    call, *_ = articles.setup(lesson)
    slug = "a" * 80
    link = articles.search(call, ids=["zh-Hant-knowledge-base-discussions_" + slug,
                                     "docs_search", "community-posts_edit", "library-guides_login", "posts_publish"])
    for invalid in ("/docs/search", "/community/posts/edit", "/library/guides/login", "/posts/publish"):
        call("article_begin", **link, mode="teach", path=invalid, code=400)
    assert articles.inspect_page(call, link, "/zh-Hant/knowledge-base/discussions/" + slug)["candidate"]


@pytest.mark.parametrize("phone_first", [False, True])
def test_phone_and_web_share_one_public_address_in_either_order(lesson, phone_first):
    call, store, link = articles.verified(lesson)
    body = record(lesson)
    if phone_first:
        assert api(lesson, "receive", **body)["state"] == "waiting"
        row, = api(lesson)["items"]
        assert row["state"] == "waiting" and not row.get("source_id")
        assert not store.objects("source")
    key = save(call, link)
    result = api(lesson, "receive", **body)
    assert result == {"state": "linked", "phone": 1, "sequence": 1}
    assert api(lesson, "receive", **body) == result
    second = record(lesson, device="c" * 64)
    assert api(lesson, "receive", **second) == {"state": "linked", "phone": 2, "sequence": 2}
    for item in api(lesson)["items"]:
        assert item["state"] == "linked" and item["source_id"] == key
    details = source_library.detail(store, key)
    assert details["phone_links"]["shares"] == details["phone_links"]["devices"] == 2
    assert len(store.objects("source")) == 1
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands").fetchone()
        assert not db.execute("SELECT 1 FROM actions").fetchone()
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1
    for secret in (body["event"], body["address"], body["device"], second["device"], body["binding"]):
        assert secret not in json.dumps([details, api(lesson)])
    first = api(lesson)["items"][0]
    assert api(lesson, "withdraw", id=first["id"])["state"] == "withdrawn"
    assert source_library.detail(store, key)["phone_links"]["shares"] == 1
    assert api(lesson, "receive", **second)["state"] == "withdrawn"


def test_wrong_site_changed_rule_raw_fields_and_rebound_events_fail_closed(lesson):
    call, store, _ = articles.verified(lesson)
    body = record(lesson)
    for extra in ({"origin": digest("https://other.example")}, {"route": "note"},
                  {"url": ORIGIN + articles.PATH}, {"title": "正文"}, {"address": "bad"}, {"epoch": True}):
        api(lesson, "receive", code=400, **{**body, **extra})
    assert not api(lesson)["items"]
    assert api(lesson, "receive", **body)["state"] == "waiting"
    for extra in ({"device": "c" * 64}, {"address": "b" * 64}):
        api(lesson, "receive", code=400, **{**body, **extra})
    status = call("status")
    binding = {k: lesson[2][k] for k in ("site", "account", "epoch")}
    search_lesson_access.change(store, dict(**binding, version=1, revision=status["revision"], action="pause"))
    api(lesson, "receive", code=400, **body)
    search_lesson_access.change(store, dict(**binding, version=1, revision=status["revision"] + 1, action="resume"))
    api(lesson, "receive", code=400, **body)
    assert not store.objects("source")


def test_stale_consent_cannot_link_a_future_source_or_leak_to_other_topic(lesson):
    call, store, _ = articles.verified(lesson)
    api(lesson, "receive", **record(lesson))
    version, policy = store.policy()
    store.configure({**policy, "paused": True}, version)
    store.configure(policy, version + 1)
    key = save(call, articles.search(call))
    assert "phone_links" not in source_library.detail(store, key)
    assert api(lesson)["items"][0]["state"] == "expired"
    other = store.workspace.create("另一个主题", business=store.scope["business_id"])
    _, _, context, client, base, scope = lesson
    result = client.post(base + "/phone-articles", params={**scope, "topic_id": other["topic_id"]},
                         json={"action": "list", "epoch": context["epoch"], "account": context["account"]})
    assert result.status_code == 200 and result.json() == {"items": []}


def test_expired_cleanup_rechecks_the_displayed_set_and_never_removes_saved_or_waiting_shares(lesson):
    call, store, link = articles.verified(lesson)
    key = save(call, link)
    linked = record(lesson)
    assert api(lesson, "receive", **linked)["state"] == "linked"
    pending = [record(lesson, address=digest(ORIGIN + f"/post/item{i}")) for i in range(3)]
    for body in pending:
        api(lesson, "receive", **body)
    original = api(lesson)
    assert "expired_snapshot" not in original
    with store.workspace.connection() as db:
        db.execute("UPDATE phone_article_refs SET expires=0 WHERE address IN (?,?)",
                   (linked["address"], pending[0]["address"]))
    snapshot = api(lesson)["expired_snapshot"]
    with store.workspace.connection() as db:
        db.execute("UPDATE phone_article_refs SET expires=4102444800 WHERE address=?", (pending[0]["address"],))
        db.execute("UPDATE phone_article_refs SET expires=0 WHERE address=?", (pending[1]["address"],))
    api(lesson, "withdraw_expired", snapshot=snapshot, code=400)
    with store.workspace.connection() as db:
        db.execute("UPDATE phone_article_refs SET expires=0 WHERE address=?", (pending[0]["address"],))
    review = api(lesson)
    assert [item["state"] for item in review["items"]] == ["waiting", "expired", "expired", "linked"]
    assert api(lesson, "withdraw_expired", snapshot=review["expired_snapshot"]) == {"withdrawn": 2}
    assert api(lesson) == {"items": [original["items"][0], original["items"][-1]]}
    for body in pending[:2]:
        assert api(lesson, "receive", **body) == {"state": "withdrawn"}
    assert source_library.detail(store, key)["phone_links"]["shares"] == 1
    assert api(lesson, "receive", **pending[2])["state"] == "waiting"


def test_missing_receipt_is_a_read_only_lookup_bound_to_the_same_share(lesson):
    call, store, link = articles.verified(lesson)
    share = record(lesson)
    assert api(lesson, "receipt", **share) == {"state": "unknown"}
    assert not api(lesson)["items"]
    first = api(lesson, "receive", **share)
    assert first == {"state": "waiting", "phone": 1, "sequence": 1}
    assert api(lesson, "receipt", **share) == first
    for change in ({"device": "f" * 64}, {"address": "e" * 64}, {"binding": "c" * 64}):
        api(lesson, "receipt", code=400, **{**share, **change})
    key = save(call, link)
    assert api(lesson, "receipt", **share) == {**first, "state": "linked"}
    assert source_library.detail(store, key)["phone_links"]["shares"] == 1
    row, = api(lesson)["items"]
    api(lesson, "withdraw", id=row["id"])
    assert api(lesson, "receipt", **share) == {"state": "withdrawn"}
    assert not api(lesson)["items"]


def test_at_capacity_replay_keeps_its_receipt_and_cleanup_allows_a_new_share(lesson):
    from plugins.operations import phone_articles

    _, store, _ = articles.verified(lesson)
    share = record(lesson)
    first = api(lesson, "receive", **share)
    context = {k: lesson[2][k] for k in ("site", "account", "epoch")}
    for _ in range(99):
        phone_articles.handle(store, {**context, **share, "action": "receive", "event": str(uuid4())})
    extra = record(lesson)
    assert api(lesson, "receive", **extra) == {"state": "full"}
    assert api(lesson, "receipt", **extra) == {"state": "unknown"}
    assert api(lesson, "receipt", **share) == first
    assert api(lesson, "receive", **share) == first
    with store.workspace.connection() as db:
        db.execute("UPDATE phone_article_refs SET expires=0 WHERE event=?", (digest(share["event"]),))
    api(lesson, "withdraw_expired", snapshot=api(lesson)["expired_snapshot"])
    assert api(lesson, "receive", **extra)["sequence"] == 101
    assert source_library.catalog(store)["phone_articles"]["count"] == 100


def test_recycled_article_hides_links_and_purge_withdraws_them(lesson):
    call, store, link = articles.verified(lesson)
    key = save(call, link)
    body = record(lesson)
    assert api(lesson, "receive", **body)["state"] == "linked"
    recycled = remove(store, "source", [key])
    row, = api(lesson)["items"]
    assert row["state"] == "unavailable" and "source_id" not in row
    assert api(lesson, "receive", **body)["state"] == "unavailable"
    change(store.workspace, {"action": "purge", "confirmed": True, "id": recycled})
    assert not api(lesson)["items"]
    assert api(lesson, "receive", **body)["state"] == "withdrawn"


def test_device_and_share_numbers_stay_stable_across_replay_restart_and_selective_withdrawal(lesson):
    from plugins.operations.workspaces import Workspaces

    call, store, link = articles.verified(lesson)
    first = record(lesson)
    second = record(lesson, device="c" * 64)
    again = record(lesson)
    replies = [api(lesson, "receive", **body) for body in (first, second, again)]
    assert [(item["phone"], item["sequence"]) for item in replies] == [(1, 1), (2, 2), (1, 3)]
    assert api(lesson, "receive", **second) == replies[1]
    source = save(call, link)
    assert source_library.detail(store, source)["phone_links"]["devices"] == 2
    Workspaces(store.workspace.root)
    rows = api(lesson)["items"]
    assert [(row["phone"], row["sequence"], row["route"]) for row in rows] == [
        (1, 3, "post"), (2, 2, "post"), (1, 1, "post")]
    api(lesson, "withdraw", id=rows[-1]["id"])
    assert api(lesson, "receive", **first) == {"state": "withdrawn"}
    assert [(row["phone"], row["sequence"]) for row in api(lesson)["items"]] == [(1, 3), (2, 2)]
    api(lesson, "withdraw", id=rows[0]["id"])
    assert source_library.detail(store, source)["phone_links"]["devices"] == 1
    assert api(lesson, "receive", **second)["phone"] == 2
    fresh = api(lesson, "receive", **record(lesson))
    assert (fresh["phone"], fresh["sequence"]) == (3, 4)
    for secret in (first["device"], first["event"], first["binding"], second["address"]):
        assert secret not in json.dumps([rows, replies])


def test_withdrawn_event_cannot_return_after_forgetting_and_reteaching(lesson):
    call, store, link = articles.verified(lesson)
    old = record(lesson)
    api(lesson, "receive", **old)
    row, = api(lesson)["items"]
    api(lesson, "withdraw", id=row["id"])
    call("article_forget", session=link["session"], revision=link["revision"])
    new = articles.search(call)
    articles.teach(call, new)
    for path in ("/post/book", "/post/tea"):
        articles.inspect_page(call, new, path, "trial")
    replay = record(lesson, event=old["event"])
    assert replay["binding"] != old["binding"]
    assert api(lesson, "receive", **replay) == {"state": "withdrawn"}
    assert not api(lesson)["items"]
    assert api(lesson, "receive", **record(lesson))["state"] == "waiting"
    assert not store.objects("source")


def test_switch_invalidates_an_open_review_but_keeps_previously_accepted_article_links(lesson):
    call, store, link = articles.verified(lesson)
    first, pending = record(lesson), record(lesson)
    assert api(lesson, "receive", **first)["state"] == "waiting"
    key = save(call, link)
    _, _, _, client, base, scope = lesson
    peer = store.workspace.create("其他主题", business=scope["business_id"])
    for selected in (peer, scope):
        assert client.put(base + "/selection", json=selected).status_code == 200
    api(lesson, "receive", code=400, **pending)
    api(lesson, "receipt", code=400, **first)
    assert source_library.detail(store, key)["phone_links"]["shares"] == 1
    assert api(lesson, "receive", **record(lesson, event=first["event"]))["sequence"] == 1
    assert api(lesson, "receive", **record(lesson))["sequence"] == 2


def test_login_round_trip_expires_prior_consent_without_reviving_it(lesson):
    from tests.plugins.test_operations_principal_ledger import login

    call, store, _ = articles.verified(lesson)
    login(store, "first")
    body = record(lesson)
    api(lesson, "receive", **body)
    login(store, "other")
    login(store, "first")
    api(lesson, "receive", code=400, **body)
    assert api(lesson)["items"][0]["state"] == "expired"
    key = save(call, articles.search(call))
    assert "phone_links" not in source_library.detail(store, key)
    assert api(lesson, "receive", **record(lesson))["state"] == "linked"


def test_upgrading_an_unnumbered_directory_preserves_replays_without_guessing_historical_routes(lesson):
    from plugins.operations.workspaces import Workspaces

    _, store, _ = articles.verified(lesson)
    first, other, repeat = record(lesson), record(lesson, device="e" * 64), record(lesson)
    for body in (first, other, repeat):
        api(lesson, "receive", **body)
    # The previous directory format had the same reference rows but no label table.
    with store.workspace.connection() as db:
        db.execute("DROP TABLE phone_article_labels")
    Workspaces(store.workspace.root)
    original = api(lesson)["items"]
    assert [(row["phone"], row["sequence"], row["route"]) for row in original] == [
        (1, 3, None), (2, 2, None), (1, 1, None)]
    assert api(lesson, "receive", **other) == {"state": "waiting", "phone": 2, "sequence": 2}
    assert api(lesson, "receive", **record(lesson)) == {"state": "waiting", "phone": 1, "sequence": 4}
    Workspaces(store.workspace.root)
    assert api(lesson)["items"][1:] == original


def test_withdrawal_erases_route_time_and_device_and_preserves_the_original_web_document(lesson):
    call, store, link = articles.verified(lesson)
    source = save(call, link)
    body = record(lesson)
    api(lesson, "receive", **body)
    entry, = api(lesson)["items"]
    api(lesson, "withdraw", id=entry["id"])
    assert not api(lesson)["items"]
    assert "phone_links" not in source_library.detail(store, source)
    with store.workspace.connection() as db:
        row = db.execute("""SELECT device,received,address,source_id,binding,expires,route
                            FROM phone_article_refs JOIN phone_article_labels USING(id) WHERE id=?""",
                         (entry["id"],)).fetchone()
        assert not any(row)
    assert api(lesson, "receive", **body) == {"state": "withdrawn"}
    assert store.objects("source")[0]["text"] == articles.TEXT


def test_only_a_scoped_confirmation_can_link_existing_text_even_if_a_source_claims_same_url(lesson):
    call, store, link = articles.verified(lesson)
    store.put("source", {"url": ORIGIN + articles.PATH, "visibility": "public", "title": "无关联记录",
                         "origins": [{"type": "manual_article", "version": 1}], "text": "不能按标题猜测"}, "older")
    assert api(lesson, "receive", **record(lesson))["state"] == "waiting"
    assert "phone_links" not in source_library.detail(store, "older")
    key = save(call, link)
    assert source_library.detail(store, key)["phone_links"]["shares"] == 1
    assert source_library.catalog(store)["phone_articles"]["count"] == 1
    call("article_forget", session=link["session"], revision=link["revision"])
    assert not api(lesson)["items"]
    assert "phone_links" not in source_library.detail(store, key)
    link = articles.search(call)
    articles.teach(call, link)
    for path in ("/post/book", "/post/tea"):
        articles.inspect_page(call, link, path, "trial")
    assert api(lesson, "receive", **record(lesson))["state"] == "waiting"
    assert save(call, link) == key
    assert api(lesson)["items"][0]["source_id"] == key

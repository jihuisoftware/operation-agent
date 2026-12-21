"""A verified public observation can corroborate manuscript text, never publish or attest account ownership."""
from uuid import uuid4

import pytest

from plugins.operations import operator_memory, phone_drafts, platform_discovery, platform_trials
from plugins.operations.policy import local_day
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins import test_operations_phone_trials as phone

lesson = articles.lesson
ORIGIN = "https://public.example.org"
PATH = articles.PATH


def register(store, suffix="", *, phone_handoff=True):
    day = local_day(store.policy()[1])
    url = ORIGIN + "/"
    platform_discovery.discover(store, day, [{"source_id": "s", "url": url, "reason": "公开讨论"}],
                                [{"id": "s", "url": url}])
    with store.workspace.connection() as db:
        candidate, = operator_memory.records(db, store.scope["business_id"], "candidate")
    ctx = dict(epoch=store.scope["run_epoch"], account=store.scope["account"])
    for action in ("enroll", "manual"):
        candidate = operator_memory.decide(store, "candidate", candidate["id"],
                                           dict(epoch=ctx["epoch"], revision=candidate["revision"], action=action))
    key = "trial:" + candidate["id"] + ":" + day
    draft = dict(platform=candidate["platform"], account=candidate["account"], candidate_id=candidate["id"],
                 trial_started=candidate["started"], title=articles.TITLE, body=articles.TEXT, day=day)
    store.put("platform_draft", draft, key)
    confirmation = {}
    if phone_handoff:
        phone_drafts.handle(store, phone.prepare(store, ctx, platform="public.example.org"))
        card, = phone.listing(store, ctx)
        confirmation = dict(published_day=day, handoff_version=card["handoff"]["version"])
    receipt = platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=0, action="release",
        account_id="shop", url=ORIGIN + PATH + suffix, **confirmation))
    return ctx, key, receipt


def setup(lesson, suffix="", *, phone_handoff=True):
    call, store, _ = articles.verified(lesson)
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    ctx, key, receipt = register(store, suffix, phone_handoff=phone_handoff)
    return call, store, articles.search(call), ctx, key, receipt


def preview(call, link, **changes):
    return articles.inspect_page(call, link, mode="read", checksum=articles.digest(PATH, **changes))


def test_explicit_comparison_only_uses_the_held_preview_and_never_adds_material_or_authority(lesson):
    call, store, link, ctx, key, _ = setup(lesson, "?utm_source=app")
    page = preview(call, link)
    assert page["trial_available"] is True
    assert "web_check" not in store.objects("platform_receipt")[0]
    args = dict(link, path=PATH, preview=page["preview"])
    call("article_compare", code=400, **args, text=articles.TEXT)
    call("article_compare", code=400, **dict(args, path="/post/tea"))
    checked = call("article_compare", **args)["web_check"]
    assert checked["state"] == "same" and checked["observed_at"]
    assert articles.TEXT not in str(checked) and "shop" not in str(checked)
    call("article_compare", code=400, **args)
    call("article_save", code=400, **args, title=articles.TITLE, text=articles.TEXT)
    row, = platform_trials.drafts(store)
    assert row["web_check"] == checked and row["publication_account"] == "shop"
    listing = phone_drafts.handle(store, dict(ctx, action="trial_list"))
    assert listing["reported"][0]["web_check"] == checked
    page = preview(call, link, text=articles.TEXT + "编辑过")
    later = call("article_compare", **link, path=PATH, preview=page["preview"])["web_check"]
    assert later["state"] == "different"
    assert not phone.listing(store, ctx)
    assert not store.objects("source") and not store.objects("metric")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='source'").fetchone()
    phone.change_draft(store, key, {"title": "已修改"})
    assert not next(platform_trials.drafts(store)).get("web_check")
    assert not phone_drafts.handle(store, dict(ctx, action="trial_list"))["reported"][0].get("web_check")


@pytest.mark.parametrize("suffix", ["?edition=2", "#/other", "/extra"])
def test_different_public_target_cannot_borrow_a_preview(lesson, suffix):
    call, store, link, *_ = setup(lesson, suffix)
    page = preview(call, link)
    assert not page.get("trial_available")
    call("article_compare", code=400, **link, path=PATH, preview=page["preview"])
    assert "web_check" not in store.objects("platform_receipt")[0]


def test_measurement_during_preview_requires_a_fresh_read_and_later_measurements_preserve_the_check(lesson):
    call, store, link, ctx, key, receipt = setup(lesson)
    old = preview(call, link)
    sample = dict(epoch=ctx["epoch"], action="measure", day=receipt["day"], name="收藏", definition="新增",
                  value=3, unit="次", window_hours=24, revision=1)
    platform_trials.record(store, key, sample)
    call("article_compare", code=400, **link, path=PATH, preview=old["preview"])
    new = preview(call, link, title="另一篇手冲指南")
    checked = call("article_compare", **link, path=PATH, preview=new["preview"])["web_check"]
    assert checked["state"] == "different"
    row, = platform_trials.drafts(store)
    assert len(row["measurements"]) == 1
    platform_trials.record(store, key, dict(sample, revision=row["revision"], name="评论"))
    latest, = platform_trials.drafts(store)
    assert len(latest["measurements"]) == 2 and latest["web_check"] == checked


@pytest.mark.parametrize("change", ["draft", "duplicate", "withdraw", "permission"])
def test_confirmation_fails_after_the_target_or_access_changes(lesson, change):
    from plugins.operations.recycle_materials import marker, url_key

    call, store, link, _, key, receipt = setup(lesson)
    page = preview(call, link)
    assert page["trial_available"]
    if change == "draft":
        phone.change_draft(store, key, {"title": "另一份样稿"})
    elif change == "duplicate":
        other = uuid4().hex
        store.put("platform_draft", store.objects("platform_draft")[0], other)
        store.put("platform_receipt", dict(receipt, content_id=other), "receipt:" + other)
    elif change == "withdraw":
        store.put("source_block", {}, marker("source-block", url_key(ORIGIN + PATH)))
    else:
        version, policy = store.policy()
        policy["modules"]["research"] = False
        store.configure(policy, version)
    call("article_compare", code=400, **link, path=PATH, preview=page["preview"])
    assert all("web_check" not in row for row in store.objects("platform_receipt"))
    assert not store.objects("source")

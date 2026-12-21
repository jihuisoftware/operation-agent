"""After a manual handoff a phone URL and an approved web article are leads, not a release."""
from uuid import uuid4

import pytest

from plugins.operations import phone_drafts, phone_trials, platform_trials
from tests.plugins import test_operations_phone_articles as phones
from tests.plugins import test_operations_phone_trials as trials
from tests.plugins import test_operations_trial_reports as reports

articles = phones.articles
lesson = phones.lesson
URL = phones.ORIGIN + articles.PATH


@pytest.fixture
def setup(lesson, monkeypatch):
    store = lesson[1].store()
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    call, store, link = articles.verified(lesson)
    monkeypatch.setattr(trials, "URL", phones.ORIGIN + "/")
    _, ctx, key, _ = trials.seed_pilot(store)
    trials.change_draft(store, key, {"title": articles.TITLE, "body": articles.TEXT})
    return store, ctx, key, call, link


def transfer(store, ctx):
    phone_drafts.handle(store, trials.prepare(store, ctx, platform="public.example.org"))
    return trials.listing(store, ctx)[0]


def choose(ctx, card):
    fields = reports.report(ctx, card, url=URL, sighting_revision=card["revision"])
    del fields["handoff_version"]
    return fields


@pytest.mark.parametrize("phone_first", [True, False])
def test_saved_article_plus_shared_address_offers_only_manual_reconciliation(lesson, setup, phone_first):
    store, ctx, key, call, link = setup
    transfer(store, ctx)
    body = phones.record(lesson)
    if phone_first:
        phones.api(lesson, "receive", **body)
    phones.save(call, link)
    if not phone_first:
        assert "sightings" not in trials.listing(store, ctx)[0]
        phones.api(lesson, "receive", **body)
    phones.api(lesson, "receive", **dict(body, event=str(uuid4()), device="c" * 64))
    _, _, _, client, base, scope = lesson
    response = client.post(base + "/phone-draft", params=scope, json=dict(ctx, action="trial_list"))
    assert response.status_code == 200
    card, = response.json()["items"]
    assert card["sightings"] == [{"url": URL, "shares": 2}]
    assert card["held"] and not store.objects("platform_receipt")
    assert articles.TEXT not in str(card) and body["event"] not in str(card)
    draft, = platform_trials.drafts(store)
    assert URL not in str(draft) and not draft["publication_url"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
    fields = choose(ctx, card)
    with pytest.raises(ValueError):
        platform_trials.record(store, key, dict(fields, handoff_version=card["handoff"]["version"]))
    with pytest.raises(ValueError):
        platform_trials.record(store, key, dict(fields, url=phones.ORIGIN + "/post/other"))
    saved = client.post("/api/plugins/operations/operator/trials/" + key, params=scope,
                        json=dict(fields, target_topic=scope["topic_id"]))
    assert saved.status_code == 200, saved.text
    receipt = saved.json()
    assert receipt["origin"] == "operator" and receipt["url"] == URL and receipt["after_handoff"]
    assert "web_check" not in receipt and "sighting_revision" not in receipt


def test_change_during_clear_or_registration_requires_fresh_confirmation(lesson, setup, monkeypatch):
    store, ctx, key, call, link = setup
    original = transfer(store, ctx)
    phones.save(call, link)
    phones.api(lesson, "receive", **phones.record(lesson))
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 121)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, dict(ctx, id=key, action="trial_clear", revision=original["revision"]))
    card, = trials.listing(store, ctx)
    assert card["can_clear"] and card["sightings"]
    phones.api(lesson, "withdraw", id=phones.api(lesson)["items"][0]["id"])
    with pytest.raises(ValueError):
        platform_trials.record(store, key, choose(ctx, card))
    fresh, = trials.listing(store, ctx)
    assert "sightings" not in fresh and fresh["held"]
    assert not store.objects("platform_receipt")


@pytest.mark.parametrize("case", ["earlier", "different", "blocked", "revised", "replaced"])
def test_excludes_old_mismatched_or_removed_sources(lesson, setup, case):
    store, ctx, key, call, link = setup
    if case == "earlier":
        phones.api(lesson, "receive", **phones.record(lesson))
    transfer(store, ctx)
    text = articles.TEXT + "补充说明" if case in ("different", "replaced") else articles.TEXT
    source = phones.save(call, link, text=text)
    if case != "earlier":
        phones.api(lesson, "receive", **phones.record(lesson))
    if case == "blocked":
        phones.remove(store, "source", [source], block=True)
    if case == "revised":
        trials.change_draft(store, key, {"body": articles.TEXT + "新版本"})
    if case == "replaced":
        # The operator approved the earlier, different words at this address.
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.text',?) WHERE id=?", (articles.TEXT, source))
    card, = trials.listing(store, ctx)
    assert "sightings" not in card and card["held"]


def test_similar_urls_stay_separate_and_replacing_a_share_invalidates_a_choice(lesson, setup):
    store, ctx, key, call, link = setup
    transfer(store, ctx)
    for path in (articles.PATH, "/post/book"):
        phones.save(call, link, path=path)
        phones.api(lesson, "receive", **phones.record(lesson, address=phones.digest(phones.ORIGIN + path)))
    card, = trials.listing(store, ctx)
    assert {row["url"] for row in card["sightings"]} == {URL, phones.ORIGIN + "/post/book"}
    first = phones.api(lesson)["items"][0]
    phones.api(lesson, "withdraw", id=first["id"])
    phones.api(lesson, "receive", **phones.record(lesson, address=phones.digest(phones.ORIGIN + "/post/book")))
    fresh, = trials.listing(store, ctx)
    assert fresh["sightings"] == card["sightings"] and fresh["revision"] != card["revision"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, choose(ctx, card))


def test_other_platform_does_not_inherit_a_lead_even_with_exact_words(lesson):
    store = lesson[1].store()
    version, policy = store.policy()
    policy["modules"]["content"] = True
    store.configure(policy, version)
    call, store, link = articles.verified(lesson)
    _, ctx, key, _ = trials.seed_pilot(store)
    trials.change_draft(store, key, {"title": articles.TITLE, "body": articles.TEXT})
    reports.handoff(store, ctx)
    phones.save(call, link)
    result = phones.api(lesson, "receive", **phones.record(lesson))
    assert result["state"] == "linked"
    card, = trials.listing(store, ctx)
    assert card["platform"] == "community.example.org" and "sightings" not in card


def test_disabling_research_hides_candidates_but_keeps_manual_reconciliation(lesson, setup):
    store, ctx, key, call, link = setup
    transfer(store, ctx)
    phones.save(call, link)
    phones.api(lesson, "receive", **phones.record(lesson))
    card, = trials.listing(store, ctx)
    assert card["sightings"]
    version, policy = store.policy()
    policy["modules"]["research"] = False
    store.configure(policy, version)
    fresh, = trials.listing(store, ctx)
    assert "sightings" not in fresh and fresh["held"]
    with pytest.raises(ValueError):
        platform_trials.record(store, key, choose(ctx, card))
    receipt = platform_trials.record(store, key, reports.report(ctx, fresh, url=URL))
    assert receipt["origin"] == "operator" and receipt["after_handoff"]

"""A refreshed public byline can corroborate a declared account and day, never ownership."""
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
import json

import pytest

from plugins.operations import phone_drafts, platform_trials
from tests.plugins import test_operations_trial_web_check as web

lesson = web.lesson
PATH = web.PATH


def start(call, link):
    preview = web.preview(call, link)
    assert preview["byline_available"] is True
    permit = call("article_byline_begin", **link, preview=preview["preview"], path=PATH)
    assert permit["mode"] == "read"
    assert len(permit["challenge"]) == 32 and "shop" not in str(permit)
    return permit


def reply(permit, author, published):
    token = sha256((permit["challenge"] + ":" + author).encode()).hexdigest() if author else ""
    return dict(path=PATH, attempt=permit["attempt"], layout="article",
                digest=web.articles.digest(PATH), author=token, published=published)


@pytest.mark.parametrize("account,days,expected_author,expected_date", [
    ("shop", 0, "same", "same"), ("Shop", -1, "different", "different"),
    ("", 0, "unknown", "same"), ("shop", None, "same", "unknown"),
])
def test_explicit_byline_check_uses_registration_timezone_and_records_only_verdicts(
        lesson, account, days, expected_author, expected_date):
    call, store, link, ctx, _, receipt = web.setup(lesson)
    midnight = datetime.fromisoformat(receipt["day"]).replace(tzinfo=timezone(timedelta(hours=8)))
    published = (midnight + timedelta(days=days)).astimezone(UTC).isoformat() if days is not None else ""
    version, policy = store.policy()
    store.configure({**policy, "timezone": "America/Los_Angeles"}, version)
    link = web.articles.search(call)
    permit = start(call, link)
    payload = reply(permit, account, published)
    result = call("article_byline_finish", **link, **payload)
    check = result["web_check"]
    assert check["state"] == "same"
    assert check["byline"] == {"author": expected_author, "day": expected_date}
    call("article_byline_finish", code=400, **link, **payload)
    assert next(platform_trials.drafts(store))["web_check"] == check
    current = phone_drafts.handle(store, dict(ctx, action="trial_list"))
    assert current["reported"][0]["web_check"] == check
    with store.connection() as db:
        records = [r[0] for r in db.execute("SELECT data FROM objects WHERE kind='platform_receipt' "
                                           "UNION ALL SELECT data FROM directory.search_lessons")]
        for field in (published, payload["author"], permit["challenge"]):
            if field:
                assert field not in json.dumps(records)
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert not store.objects("source") and not store.objects("metric")


def test_author_challenge_only_issued_after_rechecking_the_original_page(lesson):
    call, store, link, *_ = web.setup(lesson)
    item = web.preview(call, link)
    ready = call("article_byline_begin", **link, path=PATH, preview=item["preview"], guard_version=1)
    assert "challenge" not in ready and ready["phase"] == "ready"
    grant = call("article_observe", **link, attempt=ready["attempt"], path=PATH)
    assert len(grant["challenge"]) == 32
    call("article_observe", code=400, **link, attempt=ready["attempt"], path=PATH)
    checked = call("article_byline_finish", **link, **reply(grant, "shop", ""))
    assert checked["web_check"]["byline"]["author"] == "same"
    assert not store.objects("source")


def test_new_measurement_while_waiting_for_author_denies_observation(lesson):
    call, store, link, ctx, key, receipt = web.setup(lesson)
    item = web.preview(call, link)
    ready = call("article_byline_begin", **link, path=PATH, preview=item["preview"], guard_version=1)
    platform_trials.record(store, key, dict(epoch=ctx["epoch"], action="measure", day=receipt["day"],
                           name="收藏", definition="新增", value=3, unit="次", window_hours=24, revision=1))
    call("article_observe", **link, attempt=ready["attempt"], path=PATH, code=400)
    call("cancel", revision=link["revision"], attempt=ready["attempt"])
    row, = platform_trials.drafts(store)
    assert not row.get("web_check") and len(row["measurements"]) == 1


def test_cancelled_or_changed_read_cannot_be_substituted_for_a_byline(lesson):
    call, store, link, *_ = web.setup(lesson)
    first = web.preview(call, link)
    call("article_byline_begin", code=400, **link, preview=first["preview"], path="/post/tea")
    permit = start(call, link)
    payload = reply(permit, "shop", "")
    call("article_finish", code=400, **link, attempt=permit["attempt"], layout="article", digest=payload["digest"])
    for changed in (dict(path="/post/tea"), dict(digest=web.articles.digest(PATH, text="变动后的原文")),
                    dict(author="shop"), dict(published="2026-11-30T10:30:00"), dict(published="2026-02-30T00:00:00Z"),
                    dict(owned=True), dict(published="untrusted")):
        call("article_byline_finish", code=400, **link, **{**payload, **changed})
    call("cancel", revision=link["revision"], attempt=permit["attempt"])
    call("article_byline_finish", code=400, **link, **payload)
    assert "web_check" not in store.objects("platform_receipt")[0]


def test_expiry_and_layout_drift_end_the_attempt_without_approving_a_match(lesson):
    call, store, link, *_ = web.setup(lesson)
    permit = start(call, link)
    with store.connection() as db:
        db.execute("UPDATE directory.account_leases SET expires=0 WHERE command_id=?", (permit["attempt"],))
    call("article_byline_finish", code=400, **link, **reply(permit, "shop", ""))
    call("cancel", revision=link["revision"], attempt=permit["attempt"])
    fresh = start(call, link)
    result = call("article_byline_finish", **link, **dict(reply(fresh, "", ""), layout="changed", digest=""))
    assert result["article"]["blocked"] and result["passes"] == 2
    assert "web_check" not in store.objects("platform_receipt")[0]


def test_legacy_publication_day_without_a_recorded_zone_remains_unverified(lesson):
    call, store, link, *_ = web.setup(lesson)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.publication_timezone') WHERE kind='platform_receipt'")
    permit = start(call, link)
    check = call("article_byline_finish", **link, **reply(permit, "shop", "2026-01-10T08:00:00Z"))["web_check"]
    assert check["byline"] == {"author": "same", "day": "unknown"}


def test_normal_preview_cannot_make_metadata_claims_and_changed_permission_ends_the_refresh(lesson):
    call, store, link, *_ = web.setup(lesson)
    page = web.preview(call, link)
    call("article_compare", code=400, **link, path=PATH, preview=page["preview"], author="shop")
    normal = call("article_compare", **link, path=PATH, preview=page["preview"])
    assert "byline" not in normal["web_check"]
    permit = start(call, link)
    version, policy = store.policy()
    policy["modules"]["research"] = False
    store.configure(policy, version)
    call("article_byline_finish", code=400, **link, **reply(permit, "shop", ""))
    assert next(platform_trials.drafts(store))["web_check"] == normal["web_check"]

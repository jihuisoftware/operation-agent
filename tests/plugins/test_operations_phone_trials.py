"""Only manual pilot drafts can leave once for an operator-selected Android app."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from plugins.operations import operator_memory, phone_drafts, platform_discovery, platform_trials
from plugins.operations.policy import local_day
from tests.plugins import test_operations_operator_acceptance as operator

shop = operator.shop
URL = "https://community.example.org/"


@pytest.fixture
def pilot(shop):
    return seed_pilot(shop)


def seed_pilot(shop):
    day = local_day(shop.policy()[1])
    platform_discovery.discover(shop, day, [{"source_id": "s", "url": URL, "reason": "有本地讨论"}],
                                [{"id": "s", "url": URL}])
    with shop.workspace.connection() as db:
        candidate, = operator_memory.records(db, shop.scope["business_id"], "candidate")
    context = dict(epoch=shop.scope["run_epoch"], account=shop.scope["account"])
    for action in ("enroll", "manual"):
        candidate = operator_memory.decide(shop, "candidate", candidate["id"],
                                           dict(epoch=context["epoch"], revision=candidate["revision"], action=action))
    key = "trial:" + candidate["id"] + ":" + day
    data = dict(platform=candidate["platform"], account=candidate["account"], candidate_id=candidate["id"],
                trial_started=candidate["started"], title="周日书会", body="请带上喜欢的书。", day=day, metric="内部目标")
    shop.put("platform_draft", data, key)
    return shop, context, key, data


def listing(store, ctx):
    return phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]


def change_draft(store, key, fields):
    from plugins.operations.store import encoded
    with store.connection() as db:
        assert db.execute("UPDATE objects SET data=json_patch(data,?) WHERE kind='platform_draft' AND id=?",
                          (encoded(fields), key)).rowcount == 1


def prepare(store, ctx, device="a", *, platform="community.example.org"):
    card, = listing(store, ctx)
    fields = dict(ctx, revision=card["revision"], id=card["id"], device=device * 64, event=str(uuid4()))
    review = phone_drafts.handle(store, dict(fields, action="trial_prepare"))
    assert review["platform"] == card["platform"] == platform
    assert "body" not in review and "内部目标" not in str(review)
    return dict(fields, action="trial_read", review=review["review"])


def test_two_phones_compete_only_one_receives_text_and_a_lost_reply_stays_held(pilot, monkeypatch):
    store, ctx, key, data = pilot
    first, second = prepare(store, ctx), prepare(store, ctx, "b")

    def transfer(body):
        try:
            return phone_drafts.handle(store, body)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(transfer, (first, second)))
    assert [r for r in results if r] == [{"title": data["title"], "body": data["body"]}]
    assert transfer(first) is transfer(second) is None
    held, = listing(store, ctx)
    assert held["held"] and not held["can_clear"] and "body" not in held
    assert not store.objects("platform_receipt")
    reset = dict(ctx, id=key, action="trial_clear", revision=held["revision"])
    with pytest.raises(ValueError):
        phone_drafts.handle(store, reset)
    from plugins.operations import phone_trials
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 121)
    assert listing(store, ctx)[0]["can_clear"]
    assert phone_drafts.handle(store, reset) == {"state": "cleared"}
    assert transfer(first) is transfer(second) is None
    assert transfer(prepare(store, ctx, "c"))
    with pytest.raises(ValueError):
        phone_drafts.handle(store, reset)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_device_event_and_active_policy_cannot_change_during_confirmation(pilot):
    store, ctx, _, _ = pilot
    body = prepare(store, ctx)
    for changed in (dict(event=str(uuid4())), dict(device="c"*64), dict(epoch=ctx["epoch"] + 1),
                    dict(action="feedback"), dict(target="other.app")):
        with pytest.raises(ValueError):
            phone_drafts.handle(store, {**body, **changed})
    version, policy = store.policy()
    store.configure({**policy, "goal": "重新确认"}, version)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, body)
    assert not store.objects("trial_handoff")
    assert not listing(store, ctx)[0]["held"]


def test_manual_receipt_or_changed_trial_invalidates_outstanding_confirmation(pilot):
    store, ctx, key, _ = pilot
    body = prepare(store, ctx)
    change_draft(store, key, {"body": "换过的文稿"})
    with pytest.raises(ValueError):
        phone_drafts.handle(store, body)
    revised = prepare(store, ctx)
    platform_trials.record(store, key, dict(epoch=ctx["epoch"], revision=0, action="release",
                                            url=URL + "published", account_id="manual-shop"))
    assert not listing(store, ctx)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, revised)


@pytest.mark.parametrize("change", [{"content_id": "scheduled"}, {"account": "me"}, {"debug_id": "debug"},
                                    {"body": "验证码 123456"}, {"trial_started": "previous"}])
def test_no_automatic_private_or_unbound_trial_transfer(pilot, change):
    store, ctx, key, _ = pilot
    old = prepare(store, ctx)
    change_draft(store, key, change)
    assert not listing(store, ctx)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, old)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, {**old, "action": "read"})

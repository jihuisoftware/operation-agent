"""Confirmed publication should survive a move without moving the phone's authority."""
from datetime import date, timedelta
import json
from zipfile import ZipFile

import pytest

from plugins.operations import phone_drafts, platform_trials, portable
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_phone_trials as phone
from tests.plugins import test_operations_portable_handoffs as transfer
from tests.plugins import test_operations_trial_reports as reports

shop = phone.shop
pilot = phone.pilot


def completed(pilot):
    store, ctx, key, _ = pilot
    request = phone.prepare(store, ctx)
    phone_drafts.handle(store, request)
    card, = phone.listing(store, ctx)
    receipt = platform_trials.record(store, key, reports.report(ctx, card))
    return request, card, receipt


def test_repeated_moves_keep_reported_copy_blocked_without_exporting_post_details(pilot, tmp_path):
    store, _, _, draft = pilot
    request, card, receipt = completed(pilot)
    business = store.scope["business_id"]
    path = tmp_path / "reported.zip"
    assert transfer.export(store, path)["pending"] == 0
    assert portable.verify(path)["schema"] == 5
    with ZipFile(path) as archive:
        raw = archive.read("manifest.json").decode()
    for value in (request["event"], request["device"], request["review"], receipt["url"], receipt["account_id"],
                  draft["body"], draft["metric"], card["handoff"]["version"]):
        assert value not in raw

    for name in ("first", "second"):
        target = Workspaces(tmp_path / name)
        imported = portable.restore(target, path)
        assert imported["pending"] == 0 and imported["paused"]
        item, = transfer.list_records(target, business)
        assert item["state"] == "applied" and item["reviewed"] == receipt["reported_at"]
        assert item["reference"] == card["handoff"]["reference"] and item["title"] == draft["title"]
        assert item["day"] == draft["day"] and item["platform"] == draft["platform"]
        assert "review" not in item and "can_clear" not in item
        with pytest.raises(ValueError):
            transfer.list_records(target, business, action="review_trial", id=item["id"],
                                  outcome="absent", review="not-a-grant")
        restored = target.store(business, store.scope["id"])
        assert not restored.objects("trial_handoff") and not restored.objects("platform_receipt")
        assert not restored.objects("platform_draft") and not restored.policy()[1]["enabled"]
        path = tmp_path / (name + ".zip")
        assert transfer.export(restored, path)["pending"] == 0
    target.update_state("businesses", business, "resume")
    restored = target.store(business, store.scope["id"])
    version, policy = restored.policy()
    restored.configure({**policy, "enabled": True, "paused": False}, version)
    new, ctx, key, _ = phone.seed_pilot(restored)
    card, = phone.listing(new, ctx)
    assert card["transfer_block"] == "applied"
    with pytest.raises(ValueError, match="迁移"):
        phone.prepare(new, ctx)
    plan, = platform_trials.drafts(new)
    assert plan["transfer_block"] == "applied"
    with pytest.raises(ValueError, match="迁移"):
        platform_trials.record(new, key, dict(action="release", epoch=ctx["epoch"], revision=0,
                                              account_id="shop", url=phone.URL + "article/a"))
    assert not new.objects("platform_receipt")
    phone.change_draft(new, key, {"body": "内容已经变化，另行确认。"})
    assert phone.prepare(new, ctx)["id"] == key


def test_a_manually_reported_draft_without_a_phone_cannot_fabricate_a_device_handoff(pilot, tmp_path):
    store, ctx, key, _ = pilot
    platform_trials.record(store, key, dict(action="release", epoch=ctx["epoch"], revision=0,
                                            account_id="shop", url=phone.URL+"article/a"))
    path = tmp_path / "no-phone.zip"
    transfer.export(store, path)
    assert portable.verify(path)["schema"] == 2
    with ZipFile(path) as archive:
        assert b"trial_handoff" not in archive.read("manifest.json")


@pytest.mark.parametrize("field,value", [("content_id", "other"), ("origin", "system"), ("account_id", ""),
    ("after_handoff", False), ("platform", "elsewhere"), ("candidate_id", "wrong"), ("reported_at", "2026-01-01"),
    ("url", "https://elsewhere.example/post/two")])
def test_malformed_report_must_not_drop_or_confirm_the_guard(pilot, tmp_path, field, value):
    store, _, key, _ = pilot
    _, _, receipt = completed(pilot)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (json.dumps({**receipt, field:value}), "receipt:"+key))
    path = tmp_path / "invalid.zip"
    with pytest.raises(ValueError, match="交接"):
        transfer.export(store, path)
    assert not path.exists()


def test_pending_and_completed_same_platform_are_not_conflated(pilot, tmp_path):
    store, ctx, key, draft = pilot
    completed(pilot)
    earlier = (date.fromisoformat(draft["day"]) - timedelta(days=7)).isoformat()
    other = key.rsplit(":", 1)[0] + ":" + earlier
    store.put("platform_draft", {**draft, "day":earlier, "body":"另一个待核对的试稿。"}, other)
    phone_drafts.handle(store, phone.prepare(store, ctx))
    path = tmp_path / "both.zip"
    assert transfer.export(store, path)["pending"] == 1
    target = Workspaces(tmp_path / "mixed")
    portable.restore(target, path)
    rows = transfer.list_records(target, store.scope["business_id"])
    assert [row["state"] for row in rows] == ["pending", "applied"]
    assert rows[0]["review"] and "review" not in rows[1]


def test_moved_protection_crosses_topics_only_within_the_original_business(pilot, tmp_path):
    original = pilot[0]
    completed(pilot)
    path = tmp_path / "moved.zip"
    transfer.export(original, path)
    directory = Workspaces(tmp_path / "other")
    portable.restore(directory, path)
    business = original.scope["business_id"]
    directory.update_state("businesses", business, "resume")
    for owner in (business, None):
        scope = directory.create("书会" if owner else "另一间书店", business=owner)
        with directory.connection() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES ('selection',?)", (json.dumps(scope),))
        topic = directory.store(scope["business_id"], scope["topic_id"])
        version, policy = topic.policy()
        policy.update(enabled=True, paused=False, topic="门店活动", goal="组织读书会")
        policy["modules"]["content"] = True
        topic.configure(policy, version)
        store, ctx, _, _ = phone.seed_pilot(topic)
        card, = phone.listing(store, ctx)
        if owner:
            assert card["transfer_block"] == "applied"
            assert original.scope["id"] not in json.dumps(card)
            with pytest.raises(ValueError, match="迁移"):
                phone.prepare(store, ctx)
        else:
            assert "transfer_block" not in card
            assert phone.prepare(store, ctx)["id"] == card["id"]

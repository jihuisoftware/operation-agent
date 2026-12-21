"""T02/T15: a pending Android pilot survives backup, but its authority never travels."""
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from plugins.operations import phone_drafts, portable, portable_effects
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_phone_trials as phone

shop = phone.shop
pilot = phone.pilot


def export(store, path):
    return portable.export_business(store.workspace, store.scope["business_id"], path)


def list_records(directory, business, **fields):
    body = dict(action="list", business=business, epoch=directory.catalog()["run_epoch"])
    return portable_effects.review(directory, {**body, **fields})["items"]


def transfer(pilot, tmp_path):
    store, ctx, _, draft = pilot
    request = phone.prepare(store, ctx)
    phone_drafts.handle(store, request)
    path = tmp_path / "pending.zip"
    assert export(store, path)["pending"] == 1
    assert portable.verify(path)["schema"] == 5
    with ZipFile(path) as archive:
        manifest = archive.read("manifest.json").decode()
    for secret in (draft["body"], draft["metric"], request["review"], request["event"], request["device"]):
        assert secret not in manifest
    target = Workspaces(tmp_path / "other")
    assert portable.restore(target, path)["pending"] == 1
    return target, path


def test_legacy_resolution_and_wrong_profile_review_cannot_release_a_pending_trial(pilot, tmp_path):
    first, path = transfer(pilot, tmp_path)
    scope = pilot[0].scope
    business = scope["business_id"]
    second = Workspaces(tmp_path / "second")
    portable.restore(second, path)
    item, = list_records(first, business)
    assert item["reference"] == phone.listing(pilot[0], pilot[1])[0]["handoff"]["reference"]
    assert item["operation"] == "trial_handoff" and item["platform"] == "community.example.org"
    assert item["title"] == "周日书会" and item["state"] == "pending"
    assert item["review"] and not item["can_clear"] and "effect" not in item
    decision = dict(id=item["id"], outcome="applied")
    with pytest.raises(ValueError):
        list_records(first, business, action="resolve", **decision)
    decision.update(action="review_trial", review=item["review"])
    with pytest.raises(ValueError):
        list_records(second, business, **decision)
    with pytest.raises(ValueError):
        list_records(first, business, **{**decision, "outcome": "absent"})
    applied, = list_records(first, business, **decision)
    assert applied["state"] == "applied" and applied["reviewed"]
    with pytest.raises(ValueError):
        list_records(first, business, **decision)
    restored = first.store(business, scope["id"])
    assert restored.scope["paused"] and not restored.objects("trial_handoff") and not restored.objects("platform_draft")
    assert not restored.objects("platform_receipt")
    assert export(restored, tmp_path / "done.zip")["pending"] == 0
    third = Workspaces(tmp_path / "third")
    portable.restore(third, tmp_path / "done.zip")
    assert list_records(third, business)[0]["state"] == "applied"
    assert list_records(second, business)[0]["state"] == "pending"
    with restored.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_directory_stays_protected_when_other_topics_are_restored_and_refuses_a_lost_ledger(pilot, tmp_path):
    target, _ = transfer(pilot, tmp_path)
    original = Workspaces(tmp_path / "fresh").store()
    path = tmp_path / "unrelated.zip"
    export(original, path)
    portable.restore(target, path)
    with target.connection() as db:
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 4
        db.execute("DELETE FROM transfer_trials")
    with pytest.raises(ValueError, match="交接"):
        Workspaces(target.root)


def test_an_existing_visible_handoff_cannot_be_exported_as_another_manuscript(pilot, tmp_path):
    store, ctx, key, _ = pilot
    phone_drafts.handle(store, phone.prepare(store, ctx))
    phone.change_draft(store, key, {"body": "替换了原稿"})
    path = tmp_path / "mutated.zip"
    with pytest.raises(ValueError, match="交接"):
        export(store, path)
    assert not path.exists()


@pytest.mark.parametrize("first", ["layout", "handoff"])
def test_both_directory_guards_survive_mixed_imports(pilot, tmp_path, first):
    from tests.plugins import test_operations_portable_layouts as layouts

    _, handoff = transfer(pilot, tmp_path)
    source, _ = layouts.freeze(tmp_path, "comment", False)
    page = tmp_path / "layout.zip"
    export(source, page)
    directory = Workspaces(tmp_path / "both")
    for archive in ((page, handoff) if first == "layout" else (handoff, page)):
        assert portable.restore(directory, archive)["pending"] == 1
    reopened = Workspaces(directory.root)
    with reopened.connection() as db:
        assert db.execute("PRAGMA main.user_version").fetchone()[0] == 5
        db.execute("DELETE FROM transfer_effects WHERE operation='comment_layout'")
    with pytest.raises(ValueError, match="页面"):
        Workspaces(directory.root)


def test_confirmed_absence_and_completed_hand_off_do_not_create_a_pending_item(pilot, tmp_path, monkeypatch):
    from plugins.operations import phone_trials, platform_trials

    store, ctx, key, data = pilot
    phone_drafts.handle(store, phone.prepare(store, ctx))
    now = phone_trials.now()
    monkeypatch.setattr(phone_trials, "now", lambda: now + 121)
    stored, = phone.listing(store, ctx)
    phone_drafts.handle(store, dict(ctx, action="trial_clear", id=key, revision=stored["revision"]))
    assert export(store, tmp_path / "absent.zip")["pending"] == 0
    phone_drafts.handle(store, phone.prepare(store, ctx))
    sent, = phone.listing(store, ctx)
    platform_trials.record(store, key, dict(epoch=ctx["epoch"], action="release", account_id="demo",
                           revision=0, url=phone.URL + "posted", handoff_version=sent["handoff"]["version"],
                           published_day=data["day"]))
    assert export(store, tmp_path / "reported.zip")["pending"] == 0


@pytest.mark.parametrize("outcome", ["absent", "applied"])
def test_reenrolling_the_same_manual_platform_does_not_bypass_a_migrated_handoff(pilot, tmp_path, monkeypatch, outcome):
    target, _ = transfer(pilot, tmp_path)
    from plugins.operations import portable_handoffs
    scope = pilot[0].scope
    business = scope["business_id"]
    early, = list_records(target, business)
    target.update_state("businesses", business, "resume")
    restored = target.store(business, scope["id"])
    version, policy = restored.policy()
    policy.update(enabled=True, paused=False)
    restored.configure(policy, version)
    store, ctx, key, _ = phone.seed_pilot(restored)
    card, = phone.listing(store, ctx)
    assert card["transfer_block"] == "pending"
    with pytest.raises(ValueError, match="迁移"):
        phone.prepare(store, ctx)
    later = portable_handoffs.now() + 125
    monkeypatch.setattr(portable_handoffs, "now", lambda: later)
    item, = list_records(target, business)
    assert item["can_clear"]
    decision = dict(action="review_trial", id=item["id"], outcome=outcome)
    with pytest.raises(ValueError):
        list_records(target, business, review=early["review"], **decision)
    list_records(target, business, review=item["review"], **decision)
    if outcome == "absent":
        assert phone.prepare(store, ctx)["id"] == key
    else:
        with pytest.raises(ValueError, match="迁移"):
            phone.prepare(store, ctx)
        assert phone.listing(store, ctx)[0]["transfer_block"] == "applied"
    assert not store.objects("trial_handoff")
    phone.change_draft(store, key, {"body": "另一个独立的样稿"})
    assert phone.prepare(store, ctx)["id"] == key


@pytest.mark.parametrize("change", ["remove", "missing", "downgrade", "tamper", "authority"])
def test_invalid_handoff_manifest_is_rejected_before_installation(pilot, tmp_path, change):
    _, path = transfer(pilot, tmp_path)
    with ZipFile(path) as archive:
        data = json.loads(archive.read("manifest.json"))
    topic, = data["topics"]
    if change == "remove":
        topic["effects"] = []
    if change == "missing":
        topic.pop("trial_transfers")
    if change == "downgrade":
        data["schema"] = 4
    if change == "tamper":
        topic["effects"][0]["state"] = "absent"
        topic["effects"][0]["reviewed"] = "2026-12-21T00:00:00Z"
    if change == "authority":
        topic["trial_transfers"][0]["device"] = "e" * 64
    raw = json.dumps(data).encode()
    with ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", sha256(raw).hexdigest())
    directory = Workspaces(tmp_path / "broken")
    with pytest.raises(ValueError):
        portable.restore(directory, path)
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM businesses WHERE id=?", (data["business"],)).fetchone()

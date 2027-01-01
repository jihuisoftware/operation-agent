"""Move a real manuscript between isolated profiles without moving publication authority."""
import hashlib
import json
from zipfile import ZipFile

import pytest

from plugins.operations import content_library, content_release, login_status, portable
from plugins.operations import service
from plugins.operations.publication_snapshot import asset_bytes
from plugins.operations.store import Store, encoded
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_creative_release as writing
from tests.plugins import test_operations_scheduled_inboxes as inbox
from tests.plugins.test_operations_creative_decisions import confirm
from tests.plugins.test_operations_topic_training import client

manuscript = writing.manuscript


def move(store, root, monkeypatch):
    root.mkdir()
    archive = root / "business.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, archive)
    portable.verify(archive)
    home = root / "clean"
    home.mkdir()
    (home / "config.yaml").write_text("{}")
    monkeypatch.setenv("HERMES_HOME", str(home))
    directory = Workspaces()
    assert portable.restore(directory, archive)["paused"]
    return directory.store(business, store.scope["id"]), archive


def login(store, account):
    store.claim("web", busy=True)
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id=account))


def test_transfer_strips_site_permissions_including_existing_format_archives(tmp_path, monkeypatch):
    store, _ = inbox.setup_sites(tmp_path, monkeypatch)
    inbox.authorize(store)
    version, settings = store.policy()
    settings.update(web_distribution=True, publish_method="hybrid", web_visual_fallback=True,
                    web_visual_controls=True, inbox_drafts=["douyin"])
    store.configure(settings, version)
    _, original = store.policy()
    assert original["scheduled_inboxes"] and original["web_distribution"] and original["web_visual_controls"]
    imported, archive = move(store, tmp_path / "transfer", monkeypatch)
    with ZipFile(archive) as backup:
        topic, = json.loads(backup.read("manifest.json"))["topics"]
    for policy in (topic["policy"], imported.policy()[1]):
        assert not policy["web_distribution"] and not policy["scheduled_inboxes"] and not policy["inbox_drafts"]
        assert not policy["web_visual_controls"] and not policy["web_visual_fallback"]
        assert policy["publish_method"] == "normal"
        assert not policy["enabled"] and policy["paused"] and not policy["account_id"]
        assert not any(policy["allowed"].values()) and not any(policy["receive"].values())
        assert policy["modules"] == original["modules"] and policy["limits"] == original["limits"]
    assert store.policy()[1] == original
    topic["policy"] = original
    previous = tmp_path / "legacy.db"
    portable.rebuild(topic, previous)
    assert Store(previous).policy()[1] == imported.policy()[1]


def test_card_survives_two_moves_and_requires_the_original_account_and_fresh_consent(manuscript, tmp_path, monkeypatch):
    store, _, _, post = manuscript
    key = post["id"]
    card = post["selected_topic"]["creative_brief"]
    for n in range(2):
        store, archive = move(store, tmp_path / f"transfer-{n}", monkeypatch)
        assert portable.verify(archive)["schema"] == 8
        assert not store.objects("content_release") and not store.policy()[1]["allowed"]["publish"]
        assert not store.objects("asset")[0]["authorized"]
        assert not content_library.detail(store, key).get("creative_rebind")
    store.workspace.update_state("businesses", store.scope["business_id"], "resume")
    store = store.workspace.store(store.scope["business_id"], store.scope["id"])
    login(store, "other")
    assert not content_library.detail(store, key).get("creative_rebind")
    login(store, "me")
    preview = content_library.detail(store, key)
    assert not preview.get("creative_rebind")
    assert "授权" in preview["content"]["creative_unavailable"]
    image, = store.objects("asset")
    raw = asset_bytes(image, store)
    assert store.add_asset(image["file"], raw, True) == card["asset_id"]
    path = f"/content/{key}"
    with client(store) as call:
        first = call(path + "/details")
        assert not first.get("decision_offer") and not first.get("creative_preview")
        offer = first["creative_rebind"]
        assert offer["action"] == "rebind"
        login(store, "other")
        call(path + "/decision", confirm(offer), 409)
        assert not call(path + "/details").get("creative_rebind")
        login(store, "me")
        call(path + "/decision", confirm(offer), 409)
        current = call(path + "/details")["creative_rebind"]
        service.revoke_asset(store, image["id"])
        call(path + "/decision", confirm(current), 409)
        store.add_asset(image["file"], raw, True)
        call(path + "/decision", confirm(current), 409)
        request = confirm(call(path + "/details")["creative_rebind"])
        result = call(path + "/decision", request)
        assert call(path + "/decision", request) == result
        detail = call(path + "/details")
        assert detail["decision_offer"]["action"] == "decline"
        assert not detail.get("creative_rebind")
    fresh = content_release.manuscript(store, key)
    assert fresh["body"] == post["body"] and fresh["asset_ids"] == post["asset_ids"]
    rebound = fresh["selected_topic"]["creative_brief"]
    for field in ("observation", "need", "focus", "avoid", "asset_id", "facts", "limit"):
        assert rebound[field] == card[field]
    assert rebound["scope"] != card["scope"]
    assert fresh["require_operator_release"] and not fresh.get("automatic_review")
    assert not store.objects("content_release") and not store.policy()[1]["allowed"]["publish"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert fresh["state"] == "pending_review", fresh["quality"]
    assert writing.review(store, fresh, store.policy()[0])["reviewer"] == "human"
    assert not store.policy()[1]["allowed"]["publish"]


def test_mismatched_origin_card_and_manuscript_are_rejected_before_any_files_are_installed(manuscript, tmp_path):
    store, _, _, post = manuscript
    source = tmp_path / "original.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, source)
    target = Workspaces(tmp_path / "clean")
    original = target.catalog()
    with ZipFile(source) as archive:
        for change in ("slot", "body", "card", "missing", "downgraded"):
            manifest = json.loads(archive.read("manifest.json"))
            topic, = manifest["topics"]
            row, = [r for r in topic["objects"] if r["id"] == post["id"]]
            if change == "slot":
                row["creative_origin"]["slot"] = "f" * 32
            if change == "body":
                row["data"]["body"] += "改稿"
            if change == "card":
                row["data"]["selected_topic"]["creative_brief"]["observation"] = "替换原始观察"
            if change == "missing":
                row.pop("creative_origin")
            if change == "downgraded":
                manifest["schema"] = manifest.pop("creative_base")
            path = tmp_path / (change + ".zip")
            raw = encoded(manifest).encode()
            with ZipFile(path, "x") as broken:
                broken.writestr("manifest.json", raw)
                broken.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
                for name in manifest["files"]:
                    broken.writestr(name, archive.read(name))
            with pytest.raises(ValueError, match="创作卡"):
                portable.restore(target, path)
            assert target.catalog() == original
            assert not (target.root / "assets").exists() or not any((target.root / "assets").iterdir())


def test_mixed_business_preserves_cited_editions_in_the_other_topic(manuscript, tmp_path, monkeypatch):
    from plugins.operations import source_documents, source_refresh
    from plugins.operations.organization import material_id
    from plugins.operations.policy import local_day

    store, _, _, post = manuscript
    business = store.scope["business_id"]
    peer = store.workspace.create("散步路线", business=business)["topic_id"]
    other = store.workspace.store(business, peer)
    policy = other.policy()[1]
    day = local_day(policy)
    other.put("source", dict(day=day, scope_topic=policy["topic"], text="周末九点开门",
                             state="read", title="营业时间", url="https://garden.example/"), "hours")
    source, = other.objects("source")
    other.put("content", dict(title="周末开门时间", body="九点开门", asset_ids=[], source_ids=["hours"],
                              organization_ids=[material_id(policy, source)]), "guide")
    source_documents._finish_repair(other, policy, day, source, source_documents.prepared("周末十点开门"), None)
    restored, archive = move(store, tmp_path / "mixed", monkeypatch)
    with ZipFile(archive) as backup:
        data = json.loads(backup.read("manifest.json"))
        assert (data["schema"], data["creative_base"], data["base_schema"]) == (8, 7, 2)
    other = restored.workspace.store(business, peer)
    guide = content_release.manuscript(other, "guide")
    with other.connection() as db:
        changes, _ = source_refresh.changes(db, policy, guide)
        assert changes[0]["previous"] == "周末九点开门" and changes[0]["current"] == "周末十点开门"
    assert not other.objects("creative_transfer")
    assert content_release.manuscript(restored, post["id"])["body"] == post["body"]

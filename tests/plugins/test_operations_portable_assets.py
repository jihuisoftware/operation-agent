"""Business images must survive a transfer regardless of which topic opens first."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from PIL import Image
import pytest

from plugins.operations import portable, recycle, source_media, workspace_resources
from plugins.operations.publication_snapshot import asset_bytes
from plugins.operations.workspaces import Workspaces


def workspace(home, monkeypatch):
    home.mkdir()
    (home / "config.yaml").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    return Workspaces()


def photo(color):
    image = BytesIO()
    Image.new("RGB", (8, 12), color).save(image, "PNG")
    return image.getvalue()


def test_business_image_survives_removal_of_its_only_topic_copy(tmp_path, monkeypatch):
    directory = workspace(tmp_path / "original", monkeypatch)
    owner = directory.store()
    business = owner.scope["business_id"]
    first = directory.create("春季", business=business)["topic_id"]
    second = directory.create("秋季", business=business)["topic_id"]
    other = directory.create("另一业务")
    directory.store(other["business_id"], other["topic_id"]).add_asset("私人.png", photo("red"), True)
    raw = photo("green")
    key = owner.add_asset("树.png", raw, True)
    owner.put("source", {"title": "已移除主题的资料"})
    request = dict(kind="topic", business_id=business, topic_id=owner.scope["id"])
    impact = recycle.change(directory, {**request, "action": "preview"})
    recycle.change(directory, {**request, "action": "delete", "ticket": impact["ticket"]})

    archive = tmp_path / "local.zip"
    portable.export_business(directory, business, archive)
    # Only opening a sibling would populate its old local mirror.
    assert [a["id"] for a in directory.store(business, first).objects("asset")] == [key]
    target = workspace(tmp_path / "new", monkeypatch)
    portable.restore(target, archive)
    for topic in (second, first):
        restored = target.store(business, topic)
        assert not restored.objects("source")
        assert [a["id"] for a in restored.objects("asset")] == [key]
        image, = restored.objects("asset")
        assert (image["business_id"], image["topic_id"]) == (business, topic)
        assert image["authorized"] is False and asset_bytes(image, restored) == raw
    with ZipFile(archive) as package:
        data = portable.inspect(package)
        assert set(data["files"]) == {f"assets/{key}.png"}
        assert {t["id"] for t in data["topics"]} == {first, second}


def test_stale_topic_cannot_erase_withdrawal_or_promote_a_reference(tmp_path, monkeypatch):
    directory = workspace(tmp_path / "original", monkeypatch)
    owner = directory.store()
    business = owner.scope["business_id"]
    other = directory.create("图片整理", business=business)["topic_id"]
    raw = photo("blue")
    key = owner.add_asset("窗.png", raw, True)
    stale = directory.store(business, other)
    source_media.save_payload(stale, raw, "image/png")
    workspace_resources.withdraw_asset(owner, key)
    revision = owner.objects("asset")[0]["consent_revision"]
    assert not stale.objects("asset")[0].get("revoked")
    archive = tmp_path / "local.zip"
    portable.export_business(directory, business, archive)
    assert not stale.objects("asset")[0].get("revoked")

    target = workspace(tmp_path / "new", monkeypatch)
    portable.restore(target, archive)
    restored = target.store(business, other)
    for topic in (restored, target.store(business, owner.scope["id"])):
        image, = topic.objects("asset")
        assert image.get("revoked") and image.get("consent_revision") == revision
        assert image["authorized"] is False
    assert restored.add_asset("窗.png", raw, True) == key
    renewed, = target.store(business, owner.scope["id"]).objects("asset")
    assert renewed["authorized"] and not renewed["revoked"]
    reference, = restored.objects("source_image")
    assert reference["id"] == key and reference["authorized"] is False
    assert reference["usage"] == "reference_only"


def rewrite(archive, path, change):
    with ZipFile(archive) as source, ZipFile(path, "x") as target:
        data = json.loads(source.read("manifest.json"))
        change(data)
        raw = json.dumps(data, ensure_ascii=False).encode()
        target.writestr("manifest.json", raw)
        target.writestr("manifest.sha256", sha256(raw).hexdigest())
        for name in data["files"]:
            target.writestr(name, source.read(name))


def test_legacy_backup_prefers_a_withdrawal_even_when_the_first_copy_is_older(tmp_path, monkeypatch):
    directory = workspace(tmp_path / "original", monkeypatch)
    owner = directory.store()
    business = owner.scope["business_id"]
    key = owner.add_asset("花.png", photo("pink"), True)
    peer = directory.create("旧稿", business=business)["topic_id"]
    directory.store(business, peer)
    workspace_resources.withdraw_asset(owner, key)
    archive = tmp_path / "local.zip"
    portable.export_business(directory, business, archive)

    def legacy(data):
        image, = (row for row in data["topics"][0]["objects"] if row["kind"] == "asset")
        for field in ("revoked", "consent_revision", "consent_withdrawn_at", "business_id", "topic_id"):
            image["data"].pop(field, None)

    old = tmp_path / "legacy.zip"
    rewrite(archive, old, legacy)
    target = workspace(tmp_path / "new", monkeypatch)
    portable.restore(target, old)
    new_topic = target.create("新册", business=business)["topic_id"]
    image, = target.store(business, new_topic).objects("asset")
    assert image["id"] == key and image["revoked"] and image["authorized"] is False


@pytest.mark.parametrize("field", ["business_id", "topic_id", "sha256"])
def test_image_from_another_scope_or_edition_fails_before_installation(tmp_path, monkeypatch, field):
    directory = workspace(tmp_path / "original", monkeypatch)
    owner = directory.store()
    owner.add_asset("街景.png", photo("orange"), True)
    archive = tmp_path / "local.zip"
    portable.export_business(directory, owner.scope["business_id"], archive)

    def mismatch(data):
        image, = (row for row in data["topics"][0]["objects"] if row["kind"] == "asset")
        image["data"][field] = "0" * (64 if field == "sha256" else 32)

    damaged = tmp_path / "damaged.zip"
    rewrite(archive, damaged, mismatch)
    target = workspace(tmp_path / "new", monkeypatch)
    before = target.catalog()
    with pytest.raises(ValueError, match="素材"):
        portable.verify(damaged)
    with pytest.raises(ValueError, match="素材"):
        portable.restore(target, damaged)
    assert target.catalog() == before and not list((target.root / "assets").glob("*"))

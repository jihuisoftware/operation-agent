"""Offline restored manuscripts require per-image consent without editing the draft."""
from base64 import b64encode

from fastapi import FastAPI
import pytest
from starlette.testclient import TestClient

from plugins.operations import asset_consent, portable, source_media, workspace_resources
from plugins.operations import writing_drafts as drafts
from plugins.operations.dashboard.plugin_api import router
from plugins.operations.writing_document import from_plain
from tests.plugins.test_operations_portable_assets import photo, workspace


CHOICES = "/content/editor-options"
CONFIRM = "/content/writing-drafts/notes/confirm-image"


@pytest.fixture
def restored(tmp_path, monkeypatch):
    directory = workspace(tmp_path / "original", monkeypatch)
    owner = directory.store()
    business = owner.scope["business_id"]
    second = directory.create("第二册", business=business)["topic_id"]
    cover = owner.add_asset("封面.png", photo("blue"), True)
    other = owner.add_asset("内页.png", photo("orange"), True)
    reference = source_media.save_payload(owner, photo("pink"), "image/png")
    for store in (owner, directory.store(business, second)):
        drafts.create(store, dict(id="notes", request_id="save", first_save=dict(
            title="田野笔记", document=from_plain("第一天", [other, cover, reference]),
            document_version=1, original=True, cover_asset_id=cover)))
    archive = tmp_path / "backup.zip"
    portable.export_business(directory, business, archive)
    target = workspace(tmp_path / "new", monkeypatch)
    portable.restore(target, archive)
    scope = {"business_id": business, "topic_id": owner.scope["id"]}
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client, target, scope, second, (cover, other, reference)


def review(client, scope):
    response = client.get(CHOICES, params={**scope, "draft_id": "notes"})
    assert response.status_code == 200, response.text
    return response.json()["image_review"]


def upload(item, color="blue"):
    return dict(expected_revision=1, asset_id=item["id"], proof=item.get("proof"),
                name="本地.png", data=b64encode(photo(color)).decode(), authorized=True)


def test_restored_image_uses_exact_original_and_renews_only_one_business_asset(restored):
    client, directory, scope, second, ids = restored
    store = directory.store(scope["business_id"], scope["topic_id"])
    with store.connection() as db:
        before = drafts.read(db, "notes")
    status = review(client, scope)
    assert status["revision"] == 1
    cover, other, reference = status["items"]
    assert [item["id"] for item in status["items"]] == list(ids)
    assert cover["name"] == "封面.png" and cover["state"] == other["state"] == "unconfirmed"
    assert reference == {"id": ids[2], "state": "missing"}
    request = upload(cover)
    for body in (upload(cover, "orange"), upload(reference, "pink"), {**request, "authorized": False},
                 {**request, "asset_id": ids[1]}, {**request, "expected_revision": 2}):
        assert client.post(CONFIRM, json=body, params=scope).status_code in (400, 409)
    sibling = {**scope, "topic_id": second}
    assert client.post(CONFIRM, json=request, params=sibling).status_code == 409
    assert review(client, scope) == status
    response = client.post(CONFIRM, json=request, params=scope)
    assert response.status_code == 200, response.text
    assert response.json()["id"] == ids[0]
    assert client.post(CONFIRM, json=request, params=scope).status_code == 409
    for params in (scope, sibling):
        assert [row["state"] for row in review(client, params)["items"]] == ["confirmed", "unconfirmed", "missing"]
    with store.connection() as db:
        assert drafts.read(db, "notes") == before
        assert asset_consent.revisions(db, {"asset_ids": [ids[0]]}, store)[ids[0]]
        assert asset_consent.revisions(db, {"asset_ids": ids[:2]}, store) is None
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
    assert not store.objects("content") and not store.objects("source_image")[0]["authorized"]


def test_withdrawal_in_another_topic_invalidates_open_image_confirmation(restored):
    client, directory, scope, second, ids = restored
    request = upload(review(client, scope)["items"][0])
    sibling = directory.store(scope["business_id"], second)
    workspace_resources.withdraw_asset(sibling, ids[0])
    assert client.post(CONFIRM, json=request, params=scope).status_code == 409
    assert review(client, scope)["items"][0] == {"id": ids[0], "state": "revoked"}
    with sibling.connection() as db:
        assert asset_consent.revisions(db, {"asset_ids": [ids[0]]}, sibling) is None


def test_change_while_checking_the_original_cannot_be_overwritten(restored, monkeypatch):
    from plugins.operations import publication_snapshot

    client, directory, scope, second, ids = restored
    request = upload(review(client, scope)["items"][0])
    peer = directory.store(scope["business_id"], second)
    original = publication_snapshot.asset_bytes

    def withdraw_after_read(*args):
        data = original(*args)
        workspace_resources.withdraw_asset(peer, ids[0])
        return data

    monkeypatch.setattr(publication_snapshot, "asset_bytes", withdraw_after_read)
    response = client.post(CONFIRM, json=request, params=scope)
    assert response.status_code == 409, response.text
    assert review(client, scope)["items"][0]["state"] == "revoked"


def test_another_import_resets_consent_and_rejects_the_previous_profiles_open_dialog(restored, tmp_path, monkeypatch):
    client, directory, scope, _, _ = restored
    first, second, _ = review(client, scope)["items"]
    pending = upload(second, "orange")
    assert client.post(CONFIRM, json=upload(first), params=scope).status_code == 200
    archive = tmp_path / "next.zip"
    portable.export_business(directory, scope["business_id"], archive)
    another = workspace(tmp_path / "another", monkeypatch)
    portable.restore(another, archive)
    assert client.post(CONFIRM, json=pending, params=scope).status_code == 409
    current = review(client, scope)["items"]
    assert [item["state"] for item in current] == ["unconfirmed", "unconfirmed", "missing"]
    assert client.post(CONFIRM, json=upload(current[1], "orange"), params=scope).status_code == 200
    assert [item["state"] for item in review(client, scope)["items"]] == ["unconfirmed", "confirmed", "missing"]

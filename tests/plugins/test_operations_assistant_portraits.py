"""Private assistant pictures and business-scoped generation on isolated storage."""

import base64
from io import BytesIO
import uuid
import pytest
from PIL import Image
from plugins.operations import (
    assistant_portraits as images,
    business_assistant as assistant,
    portable,
)
from plugins.operations.store import Store
from plugins.operations.workspaces import Workspaces


def payload():
    out = BytesIO()
    Image.new("RGB", (760, 540), "salmon").save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def fields(store):
    return dict(
        business=store.scope["business_id"],
        epoch=store.scope["run_epoch"],
        revision=0,
        name="小夏",
    )


def test_private_upload_scope_restore_and_legacy(tmp_path):
    store = Store()
    directory = store.workspace
    data = fields(store)
    business = data["business"]
    row = assistant.update(directory, {**data, "image": payload()})
    key = row["portrait"]
    assert not store.objects("asset")
    for size in images.SIZES:
        assert images.decode(
            images.thumbnail(directory, business, key, size)["data"]
        ).size == (size, size)
    with pytest.raises(KeyError):
        images.thumbnail(directory, "other", key, 64)
    with pytest.raises(ValueError):
        assistant.update(directory, {**data, "portrait": "p02"})
    older = assistant.update(
        directory, {**data, "revision": 1, "name": "晓晓", "avatar": ""}
    )
    assert older["portrait"] == key
    zipfile = tmp_path / "backup.zip"
    portable.export_business(directory, business, zipfile)
    restored = Workspaces(tmp_path / "other")
    portable.restore(restored, zipfile)
    assert images.thumbnail(restored, business, key, 64) == images.thumbnail(
        directory, business, key, 64
    )
    changed = assistant.update(directory, {**data, "revision": 2, "portrait": "p24"})
    assert changed["portrait"] == "p24"
    with pytest.raises(KeyError):
        images.thumbnail(directory, business, key, 64)
    assert (
        assistant.update(directory, {**data, "revision": 3, "avatar": "☕"})["portrait"]
        == ""
    )


def test_invalid_or_stopped_never_overwrites():
    store = Store()
    data = fields(store)
    for bad in [
        {"image": "bad"},
        {"image": base64.b64encode(b"not an image").decode()},
        {"portrait": "p25"},
        {"portrait": "https://invalid.example"},
    ]:
        with pytest.raises(ValueError):
            assistant.update(store.workspace, {**data, **bad})
    store.workspace.create("另一个业务")
    with pytest.raises(ValueError):
        assistant.update(store.workspace, {**data, "image": payload()})


def test_generation_is_explicit_bounded_and_does_not_apply(monkeypatch):
    from plugins.operations import visual_provider

    store = Store()
    calls = []

    def generate(prompt, aspect_ratio):
        calls.append((prompt, aspect_ratio))
        return {"image": "fake", "usage": {"total_tokens": 15}}

    monkeypatch.setattr(
        visual_provider, "selection", lambda: {"model": "test", "provider": "mock"}
    )
    monkeypatch.setattr(visual_provider, "generate", generate)
    monkeypatch.setattr(
        visual_provider, "image_bytes", lambda result: base64.b64decode(payload())
    )
    body = {
        **fields(store),
        "request_id": str(uuid.uuid4()),
        "description": "短发 绿色衬衫",
    }
    with pytest.raises(ValueError):
        images.generate(store, body)
    assert not calls
    body["confirm"] = True
    assert images.generate(store, body)["data"]
    with pytest.raises(ValueError):
        images.generate(store, body)
    assert len(calls) == 1 and calls[0][1] == "square"
    assert "小夏" not in calls[0][0]
    with store.connection() as db:
        assert assistant.profile(db, body["business"]) == {"revision": 0}
        usage = db.execute(
            "SELECT state FROM directory.model_budget_usage WHERE id LIKE 'assistant-image:%'"
        ).fetchall()
        assert len(usage) == 1 and usage[0][0] in ("unknown", "confirmed")
    assert not store.objects("asset")


def test_new_business_saves_choice_once(tmp_path):
    from plugins.operations.business_folders import create

    directory = Workspaces()
    body = dict(
        name="社区咖啡",
        folder=str(tmp_path / "coffee"),
        request_id=str(uuid.uuid4()),
        portrait="p01",
        assistant_name="小夏",
        assistant_style="自然",
    )
    scope = create(directory, body)
    assert create(directory, body) == scope
    with directory.connection() as db:
        profile = assistant.profile(db, scope["business_id"])
        assert (profile["portrait"], profile["name"], profile["revision"]) == (
            "p01",
            "小夏",
            1,
        )


def test_portrait_http_profile_isolation_and_unknown_origins(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    other = tmp_path / "profiles" / "other"
    other.mkdir(parents=True)
    (other / "config.yaml").write_text("{}")
    (tmp_path / "config.yaml").write_text("{}")
    store = Store()
    data = fields(store)
    base = "/api/plugins/operations/assistant/"
    with TestClient(web_server.app) as client:
        assert client.get(base + "portrait").status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        result = client.put(
            base + "business-profile", json={**data, "image": payload()}
        )
        assert result.status_code == 200, result.text
        current = result.json()
        params = dict(business=data["business"], portrait=current["portrait"], size=64)
        assert "image" not in current and "data" not in current
        assert client.get(base + "portrait", params=params).status_code == 200
        assert (
            client.get(
                base + "portrait", params={**params, "profile": "other"}
            ).status_code
            == 404
        )
        assert (
            client.get(base + "portrait", params={**params, "size": 2048}).status_code
            == 400
        )
        assert (
            client.put(
                base + "business-profile", json={**data, "image": payload()}
            ).status_code
            == 409
        )
        assert (
            client.post(base + "portrait/generate", json={"confirm": False}).status_code
            == 400
        )

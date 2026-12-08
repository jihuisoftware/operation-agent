import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
import uuid

import pytest
from PIL import Image

from hermes_cli import projects_db
from plugins.operations import business_folders as folders, folder_files, folder_library
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    return Workspaces()


def new(path, name="门店", **fields):
    return {
        "name": name,
        "folder": str(path),
        "request_id": str(uuid.uuid4()),
        **fields,
    }


def test_concurrent_topic_images_are_saved_in_the_shared_folder(directory, tmp_path):
    from plugins.operations.source_media import save_payload

    root = tmp_path / "采集"
    scope = folders.create(directory, new(root))
    business = scope["business_id"]
    topics = [scope["topic_id"], directory.create("另一主题", business=business)["topic_id"]]
    stores = [directory.store(business, topic) for topic in topics]
    start = Barrier(len(stores))

    def collect(store):
        start.wait(timeout=10)
        for i in range(20):
            payload = BytesIO()
            Image.new("RGB", (2, 2), (i, 0, 0)).save(payload, format="PNG")
            identity = save_payload(store, payload.getvalue(), "image/png")
            path = root / "主题" / store.scope["id"] / "参考图片" / f"{identity}.png"
            assert path.read_bytes() == payload.getvalue()

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        list(pool.map(collect, stores))


def test_projects_binding_replay_conflicts_and_move(directory, tmp_path):
    path = tmp_path / "my shop"
    path.mkdir()
    with projects_db.connect_closing() as db:
        project = projects_db.create_project(
            db, name="existing", primary_path=str(path)
        )
    body = new(path)
    with pytest.raises(ValueError, match="关联已有项目"):
        folders.create(directory, body)
    scope = folders.create(directory, {**body, "project_id": project})
    assert folders.create(directory, {**body, "project_id": project}) == scope
    with pytest.raises(ValueError, match="目录"):
        folders.create(directory, new(path / "nested"))
    business = scope["business_id"]
    assert folders.online(folders.binding(directory, business)) == path
    target = tmp_path / "relocated"
    path.rename(target)
    with pytest.raises(ValueError, match="离线"):
        folders.online(folders.binding(directory, business))
    folders.configure(directory, business, {"folder": str(target)})
    with projects_db.connect_closing() as db:
        assert projects_db.get_project(db, project).primary_path == str(target)
    assert directory.store(business, scope["topic_id"]).policy()[1]["topic"] == "门店"


def test_new_outputs_and_pending_writes_preserve_existing_files(directory, tmp_path):
    scope = directory.create("测试")
    store = directory.store(scope["business_id"], scope["topic_id"])
    store.put("content", {"title": "标题", "body": "原稿"}, "first")
    folder = tmp_path / "work"
    folders.configure(directory, scope["business_id"], {"folder": str(folder)})
    assert not list(folder.rglob("*.md"))
    store.put("content", {"title": "标题", "body": "新绑定后的稿件"}, "bound")
    (path,) = folder.rglob("*.md")
    path.write_text("# 标题\n\n修改版")
    folder_files.retry_pending(store)
    assert path.read_text().endswith("修改版")
    store.put("content", {"title": "标题", "body": "第二篇"}, "second")
    assert len(list(folder.rglob("*.md"))) == 2
    offline = tmp_path / "offline"
    folder.rename(offline)
    store.put(
        "report", {"day": "2026-12-01", "markdown": "正式日报"}, "report:2026-12-01"
    )
    assert not folder.exists()
    offline.rename(folder)
    folder_files.retry_pending(store)
    assert any(p.read_text() == "正式日报" for p in folder.rglob("*.md"))
    store.put("content", {"title": "咖啡新品" * 36, "body": "长标题的正式稿"}, "long")
    assert any("长标题的正式稿" in file.read_text() for file in folder.rglob("*.md"))
    with pytest.raises(ValueError):
        folder_library.raw_file(store, "../private.csv")
    folder_library.upload(store, "活动.txt", "aGVsbG8=")
    assert folder_library.reference(store, "业务原件/活动.txt", "source")["id"]
    assert folder_library.browse(store, "业务原件")[0]["referenced"]


def test_saved_images_hashes_and_restricted_tables(directory, tmp_path):
    from plugins.operations import business_store
    from plugins.operations.publication_snapshot import asset_bytes
    from plugins.operations.source_media import save_payload

    scope = directory.create("甲")
    store = directory.store(scope["business_id"], scope["topic_id"])
    root = tmp_path / "甲"
    folders.configure(directory, scope["business_id"], {"folder": str(root)})
    image = BytesIO()
    Image.new("RGB", (5, 5)).save(image, "PNG")
    raw = image.getvalue()
    identity = store.add_asset("产品.png", raw, True)
    # Reference images live in their own namespace and carry no publishing permission.
    ref = BytesIO()
    Image.new("RGB", (6, 6)).save(ref, "PNG")
    save_payload(store, ref.getvalue(), "image/png")
    secret = root / "会员.csv"
    secret.write_bytes("产品,数量\n咖啡,3".encode())
    upload = folder_library.reference(store, "会员.csv", "private")
    assert not secret.exists()
    assert business_store.file_data(store, upload["upload_id"])[1].endswith(
        "咖啡,3".encode()
    )
    mirror = root / "共享素材" / "产品.png"
    assert mirror.read_bytes() == raw
    mirror.write_bytes(b"changed")
    assert asset_bytes(store.objects("asset")[0], store) == raw
    assert mirror.read_bytes() == b"changed"
    assert list(root.rglob("*.csv")) == []
    assert {r["id"] for r in store.objects("asset")} == {identity}


def test_external_edit_creates_independent_draft_and_preserves_source(
    directory, tmp_path
):
    from plugins.operations.writing_document import project
    from plugins.operations.writing_drafts import detail

    root = tmp_path / "写作"
    scope = folders.create(directory, new(root))
    store = directory.store(scope["business_id"], scope["topic_id"])
    store.put(
        "content",
        {
            "title": "初稿",
            "body": "原文",
            "source_ids": [],
            "asset_ids": [],
            "authorship": {"kind": "human_original", "declared": True},
        },
        "article",
    )
    (file,) = root.rglob("*.md")
    file.write_text("# 新稿\n\n修改后的正文")
    result = folder_library.reference(
        store, file.relative_to(root).as_posix(), "revision"
    )
    assert result == folder_library.reference(
        store, file.relative_to(root).as_posix(), "revision"
    )
    draft = detail(store, result["draft"])
    assert draft["folder_revision"] and draft["title"] == "新稿"
    assert project(draft["document"])["body"] == "修改后的正文"
    assert store.objects("content")[0]["body"] == "原文"


def test_folder_http_creation_and_scoped_file_browsing(directory, tmp_path):
    from hermes_cli import web_server
    from starlette.testclient import TestClient

    base = "/api/plugins/operations"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert (
            client.post(
                base + "/workspaces", json={"action": "create", "name": "缺少目录"}
            ).status_code
            == 400
        )
        body = {**new(tmp_path / "本店"), "action": "create"}
        response = client.post(base + "/workspaces", json=body)
        assert response.status_code == 200, response.text
        scope = response.json()
        assert client.post(base + "/workspaces", json=body).json() == scope
        copy = {
            **new(tmp_path / "分店", name="分店", copy_topic=scope["topic_id"]),
            "action": "create",
        }
        other = client.post(base + "/workspaces", json=copy).json()

        def api(method, name, owner, body=None):
            return client.request(
                method, base + "/business-folder" + name, params=owner, json=body
            )

        for method in ("GET", "POST"):
            assert api(method, "/migration", scope).status_code == 404
        assert api("POST", "/retry-writes", scope).json() == {"ok": True}
        assert api("GET", "", scope).json()["folder"] == body["folder"]
        assert (
            api(
                "POST",
                "/files",
                scope,
                {
                    "action": "upload",
                    "name": "手册.md",
                    "data": base64.b64encode(b"doc").decode(),
                },
            ).status_code
            == 200
        )
        assert api("GET", "/files", other).json() == []
        assert (
            api("GET", "/files", {**other, "topic_id": scope["topic_id"]}).status_code
            == 404
        )
        assert (
            api(
                "POST", "/files", scope, {"action": "source", "path": "../secret"}
            ).status_code
            == 400
        )


def test_reference_image_can_later_be_authorized_without_changing_its_reference(
    directory, tmp_path
):
    from plugins.operations.source_media import save_payload
    from plugins.operations.dashboard.source_api import image
    from plugins.operations.workspaces import ACTIVE_SCOPE

    scope = folders.create(directory, new(tmp_path / "pictures"))
    store = directory.store(scope["business_id"], scope["topic_id"])
    pic = BytesIO()
    Image.new("RGB", (6, 6)).save(pic, "PNG")
    raw = pic.getvalue()
    digest = save_payload(store, raw, "image/png")
    topic = directory.create("其他主题", business=scope["business_id"])
    other = directory.store(scope["business_id"], topic["topic_id"])
    assert store.add_asset("授权.png", raw, True) == digest
    save_payload(other, raw, "image/png")
    token = ACTIVE_SCOPE.set((scope["business_id"], topic["topic_id"]))
    try:
        assert image(digest)["authorized"] is False
    finally:
        ACTIVE_SCOPE.reset(token)
    assert (
        store.objects("source_image")[0]["id"]
        == other.objects("asset")[0]["id"]
        == digest
    )


def test_profile_fences_on_folder_binding(directory, tmp_path, monkeypatch):
    path = tmp_path / "isolated"
    body = new(path)
    folders.create(directory, body)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile2"))
    with pytest.raises(ValueError, match="属于其他业务"):
        folders.create(Workspaces(), body)


def test_concurrent_creation_is_one_business_and_project(directory, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    body = new(tmp_path / "同一目录")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: folders.create(directory, body), range(2)))
    assert results[0] == results[1]
    with projects_db.connect_closing() as db:
        assert len(projects_db.list_projects(db)) == 1
    assert len([b for b in directory.catalog()["businesses"] if b["folder"]]) == 1

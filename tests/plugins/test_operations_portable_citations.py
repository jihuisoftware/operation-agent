"""A portable manuscript can still compare the edition it cited before a repair."""
import hashlib
import json
from zipfile import ZipFile

import pytest

from plugins.operations import content_library, portable, source_documents, source_refresh
from plugins.operations.store import encoded
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_content_review as support

manuscript = support.manuscript


def setup(manuscript):
    store, policy, day, draft = manuscript
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.raw_text','不可迁移的旧提取内容') WHERE kind='source'")
    source, = store.objects("source")
    for text in ("中间补读版本，不应进入迁移包", "最终正文，节假日十点开放。"):
        source_documents._finish_repair(store, store.policy()[1], day, source, source_documents.prepared(text), None)
        source, = store.objects("source")
    other = store.put("source", dict(scope_topic=policy["topic"], text="无关来源的旧版本", url="https://example.org/park"))
    row = next(item for item in store.objects("source") if item["id"] == other)
    source_documents._finish_repair(store, store.policy()[1], day, row, source_documents.prepared("公园介绍"), None)
    return store, draft


def test_two_restores_preserve_only_the_public_edition_still_cited_by_the_manuscript(manuscript, tmp_path, monkeypatch):
    store, draft = setup(manuscript)
    business, topic = store.scope["business_id"], store.scope["id"]
    for move in range(2):
        archive = tmp_path / f"edition-{move}.zip"
        portable.export_business(store.workspace, business, archive)
        assert portable.verify(archive)["schema"] == 7
        with ZipFile(archive) as z:
            data = json.loads(z.read("manifest.json"))
        raw = encoded(data)
        assert "不可迁移的旧提取内容" not in raw and "中间补读版本" not in raw and "无关来源的旧版本" not in raw
        home = tmp_path / f"restore-{move}"
        home.mkdir()
        (home / "config.yaml").write_text("{}")
        monkeypatch.setenv("HERMES_HOME", str(home))
        target = Workspaces()
        portable.restore(target, archive)
        store = target.store(business, topic)
        current = content_library.detail(store, draft["id"])["content"]
        assert current.get("source_refresh")
        with store.connection() as db:
            rows, _ = source_refresh.changes(db, store.policy()[1], current)
            assert rows[0]["previous"] == "路线开放时间为九点"
            assert rows[0]["current"] == "最终正文，节假日十点开放。"
            assert db.execute("SELECT count(*) FROM objects WHERE kind='source_revision'").fetchone()[0] == 1
        assert not store.policy()[1]["enabled"] and not store.objects("content_release")
        assert not store.objects("asset")[0]["authorized"]
    scope = data["topics"][0]
    row = next(item for item in scope["objects"] if item["id"] == "source")
    history = row.pop("cited_editions")
    _reject(tmp_path / "missing.zip", data, archive)
    row["cited_editions"] = history
    data["schema"] = 2
    _reject(tmp_path / "older.zip", data, archive)
    data["schema"] = 7
    row["data"]["text"] = "内容意外被覆盖"
    _reject(tmp_path / "changed.zip", data, archive)
    _review_after_new_consent(target, business, topic, draft["id"])


def _reject(bad, data, archive):
    payload = encoded(data).encode()
    with ZipFile(bad, "w") as z:
        z.writestr("manifest.json", payload)
        z.writestr("manifest.sha256", hashlib.sha256(payload).hexdigest())
        with ZipFile(archive) as source:
            for filename in data["files"]:
                z.writestr(filename, source.read(filename))
    with pytest.raises(ValueError, match="引用"):
        portable.verify(bad)


def _review_after_new_consent(target, business, topic, identity):
    from plugins.operations.publication_snapshot import asset_bytes

    target.update_state("businesses", business, "resume")
    store = target.store(business, topic)
    row = content_library.detail(store, identity)["content"]
    body = dict(content_revision=row["content_revision"], version=row["policy_version"], expected_release_revision=0)
    with pytest.raises(ValueError, match="配图授权"):
        source_refresh.handle(store, identity, dict(body, action="preview"))
    cover = store.objects("asset")[0]
    assert store.add_asset(cover["file"], asset_bytes(cover, store), True) == cover["id"]
    store = target.store(business, topic)
    review = source_refresh.handle(store, identity, dict(body, action="preview"))
    changes = review.pop("changes")
    source_refresh.handle(store, identity, dict(body, action="apply", confirmed=[item["id"] for item in changes], **review))
    updated = content_library.detail(store, identity)["content"]
    assert updated["require_operator_release"] and not updated.get("material_problem")
    assert not store.objects("content_release") and not store.policy()[1]["allowed"]["publish"]


@pytest.mark.parametrize("private", ["current", "history"])
def test_no_old_text_is_attached_when_the_source_is_private(manuscript, private, tmp_path):
    store, _ = setup(manuscript)
    with store.connection() as db:
        kind = "source" if private == "current" else "source_revision"
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE kind=?", (kind,))
    path = tmp_path / "private.zip"
    portable.export_business(store.workspace, store.scope["business_id"], path)
    assert portable.verify(path)["schema"] == 2
    with ZipFile(path) as z:
        topic, = json.loads(z.read("manifest.json"))["topics"]
    assert not any("cited_editions" in item for item in topic["objects"])
    assert "不可迁移的旧提取内容" not in encoded(topic)

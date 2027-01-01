"""Offline working copies must remain editable in their own topic after a move."""
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from plugins.operations import portable, writing_drafts as drafts
from plugins.operations.store import encoded
from plugins.operations.workspaces import Workspaces
from plugins.operations.writing_document import from_plain


@pytest.fixture
def backup(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    directory = Workspaces()
    first = directory.store()
    business = first.scope["business_id"]
    peer = directory.create("第二册", business=business)["topic_id"]
    for index, store in enumerate((first, directory.store(business, peer))):
        fields = dict(title="旅行手记", document=from_plain(f"第{index}册\n一段未完成的工作稿。"), document_version=1,
                      source_ids=["missing-reference"])
        drafts.create(store, dict(id="notes", request_id="begin", first_save=fields))
    path = tmp_path / "working.zip"
    portable.export_business(directory, business, path)
    return path, business, (first.scope["id"], peer)


def rewrite(path, change):
    with ZipFile(path) as archive:
        data = json.loads(archive.read("manifest.json"))
        first, second = data["topics"]
        row, = (row for row in first["objects"] if row["kind"] == "writing_draft")
        change(row, second)
        raw = encoded(data).encode()
        output = path.with_name("altered.zip")
        with ZipFile(output, "x") as altered:
            for name in data["files"]:
                altered.writestr(name, archive.read(name))
            altered.writestr("manifest.json", raw)
            altered.writestr("manifest.sha256", sha256(raw).hexdigest())
    return output


@pytest.mark.parametrize("change", [
    pytest.param(lambda row, _: row.update(id="writing-draft:another"), id="storage-key"),
    pytest.param(lambda row, _: row["data"].update(document=from_plain("并非保存的正文")), id="stale-digest"),
    pytest.param(lambda row, _: row["data"].update(revision=False), id="revision"),
    pytest.param(lambda row, _: row["data"].update(origin={"kind": "unsupported"}), id="origin"),
    pytest.param(lambda row, peer: row["data"].update(topic_id=peer["id"]), id="topic"),
    pytest.param(lambda row, _: row["data"].update(has_content=False), id="invisible"),
    pytest.param(lambda row, _: row["data"].update(business_id="different"), id="business"),
    pytest.param(lambda row, _: row["data"].update(archived="false"), id="archive-flag"),
])
def test_bad_draft_is_rejected_before_installation(backup, tmp_path, change):
    archive, _, _ = backup
    changed = rewrite(archive, change)
    target = Workspaces(tmp_path / "clean")
    before = target.catalog()
    with pytest.raises(ValueError, match="草稿"):
        portable.verify(changed)
    with pytest.raises(ValueError, match="草稿"):
        portable.restore(target, changed)
    assert target.catalog() == before


def test_draft_with_unsupported_document_is_not_accepted_with_updated_digest(backup):
    def replace(row, _):
        value = row["data"]
        value["document"]["content"][0]["type"] = "unknown-block"
        value["input_digest"] = drafts.input_digest(value)

    with pytest.raises(ValueError, match="草稿"):
        portable.verify(rewrite(backup[0], replace))


def test_duplicate_object_keys_are_rejected_before_restoring_either_topic(backup, tmp_path):
    archive, _, _ = backup
    changed = rewrite(archive, lambda _, peer: peer["objects"].append(peer["objects"][0]))
    with pytest.raises(ValueError, match="重复"):
        portable.restore(Workspaces(tmp_path / "clean"), changed)


def test_archived_and_empty_working_copies_stay_hidden_after_a_move(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    store = Workspaces().store()
    drafts.create(store, dict(id="empty", request_id="scratch"))
    drafts.create(store, dict(id="old", request_id="first", first_save=dict(
        title="不再使用", document_version=1, document=from_plain("保留文字"))))
    drafts.archive(store, "old", dict(request_id="archive", expected_revision=1))
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.has_content') WHERE kind='writing_draft'")
    archive = tmp_path / "old.zip"
    business = store.scope["business_id"]
    portable.export_business(store.workspace, business, archive)
    target = Workspaces(tmp_path / "clean")
    portable.restore(target, archive)
    current = target.store(business, store.scope["id"])
    assert not drafts.listing(current)["items"]
    with current.connection() as db:
        assert drafts.read(db, "old")["archived"] and drafts.read(db, "empty")["revision"] == 1


def test_same_key_in_two_topics_keeps_each_working_copy_and_allows_local_correction(backup, tmp_path):
    archive, business, topics = backup
    target = Workspaces(tmp_path / "clean")
    assert portable.verify(archive)["topics"] == 2
    assert portable.restore(target, archive)["paused"]
    for index, topic in enumerate(topics):
        store = target.store(business, topic)
        with store.connection() as db:
            draft = drafts.read(db, "notes")
        assert draft["document"] == from_plain(f"第{index}册\n一段未完成的工作稿。")
        assert draft["source_ids"] == ["missing-reference"]
        request = dict(drafts.fields(draft), source_ids=[], expected_revision=1, request_id="repair")
        assert drafts.save(store, "notes", request)["revision"] == 2
        assert drafts.save(store, "notes", request)["revision"] == 2
        with store.connection() as db:
            assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
        assert not store.objects("content") and not store.objects("content_release")

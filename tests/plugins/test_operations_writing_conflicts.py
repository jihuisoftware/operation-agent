"""Resolving a writing conflict is scoped, non-destructive and safe to retry."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Barrier

import pytest

from plugins.operations import writing_drafts as drafts
from plugins.operations.workspaces import Workspaces
from plugins.operations.writing_document import from_plain


@pytest.fixture
def notebooks(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}", encoding="utf-8")
    directory = Workspaces()
    first = directory.store()
    business = first.scope["business_id"]
    second = directory.store(business, directory.create("另一本", business=business)["topic_id"])
    for store in (first, second):
        drafts.create(store, dict(id="notes", request_id="begin", first_save={
            "title": "共享标题", "document_version": 1, "document": from_plain("原文"), "original": True,
        }))
    return first, second


def test_conflict_copy_requires_the_reviewed_topic_and_source_revision(notebooks):
    first, second = notebooks
    before = drafts.detail(first, "notes")
    local = {**drafts.fields(before), "title": "窗口一", "document": from_plain("保留这一句")}
    request = dict(copy_from="notes", local=local, request_id="branch", copy_guard=before["copy_guard"])
    with pytest.raises(drafts.DraftConflict):
        drafts.create(second, request)
    drafts.save(first, "notes", dict(local, title="窗口二", expected_revision=1, request_id="other"))
    with pytest.raises(drafts.DraftConflict):
        drafts.create(first, request)
    for store in notebooks:
        assert len(store.objects("writing_draft")) == 1
        assert not store.objects("content")


def test_confirmed_copy_replays_one_receipt_without_changing_the_other_version(notebooks):
    store, _ = notebooks
    before = drafts.detail(store, "notes")
    original = drafts.fields(before)
    remote = {**original, "title": "另一个窗口"}
    drafts.save(store, "notes", dict(remote, request_id="edit", expected_revision=1))
    local = {**original, "title": "我的改稿", "document": from_plain("编辑时的正文"), "source_ids": ["note-1"]}
    with pytest.raises(drafts.DraftConflict):
        drafts.save(store, "notes", dict(local, request_id="local", expected_revision=1))
    current = drafts.detail(store, "notes")
    request = dict(copy_from="notes", local=local, request_id="branch", copy_guard=current["copy_guard"])
    gate = Barrier(2, timeout=12)

    def keep():
        gate.wait()
        return drafts.create(store, request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [pool.submit(copy_context().run, keep) for _ in range(2)]
        receipt = first.result()
        assert receipt == second.result()
    assert receipt == drafts.create(store, request)
    with pytest.raises(drafts.DraftConflict):
        drafts.create(store, {**request, "local": {**local, "title": "另一份修改"}})
    copy = drafts.detail(store, receipt["id"])
    assert copy["copied_from"] == "notes" and drafts.fields(copy) == local
    assert copy["revision"] == 1 and copy["origin"] == current["origin"]
    assert drafts.detail(store, "notes") == current
    assert len(store.objects("writing_draft")) == 2
    assert not store.objects("content")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()

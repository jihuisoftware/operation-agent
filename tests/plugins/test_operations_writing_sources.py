"""Editing and submitting a manuscript must agree about inherited references."""
from starlette.testclient import TestClient
import pytest

from plugins.operations import writing_drafts as drafts, writing_submission
from plugins.operations.recycle import change
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins import test_operations_content_review as support
from tests.plugins import test_operations_phone_articles as phone
from tests.plugins.test_operations_article_observations import save
from tests.plugins.test_operations_recycle import target
from tests.plugins.test_operations_recycle_materials import remove
from tests.plugins.test_operations_writing import request

cover_manuscript = support.manuscript
lesson = articles.lesson


def options(store, **query):
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get("/api/plugins/operations/content/editor-options", params=target(store, **query))
        assert response.status_code == 200, response.text
        return response.json()


def test_derived_draft_keeps_its_required_sources_when_unchecked_behind_a_new_citation(cover_manuscript):
    store, _, _, parent = cover_manuscript
    store.put("source", {"title": "补充路线", "url": "https://walk.invalid/", "text": "补充材料"}, "extra")
    draft = drafts.create(store, request(from_content=parent["id"]))["id"]
    fields = drafts.fields(drafts.detail(store, draft))
    drafts.save(store, draft, request(**{**fields, "source_ids": ["extra"]}, expected_revision=1))
    action = target(store, kind="materials", material="source", ids=["source"])
    impact = change(store.workspace, dict(action, action="preview"))
    assert impact["counts"]["references"] == 2
    receipt = change(store.workspace, dict(action, action="delete", ticket=impact["ticket"]))["id"]
    detail = drafts.detail(store, draft)
    assert not detail["preview"]["can_submit"]
    assert "source_evidence" not in detail
    panel = options(store, draft_id=draft)
    assert panel["required_source_ids"] == panel["missing_source_ids"] == ["source"]
    assert "路线信息" not in str(panel)
    with pytest.raises(ValueError, match="原稿来源"):
        writing_submission.submit(store, draft, request(expected_revision=2, mode="new", version=1))
    assert len(store.objects("content")) == 1
    change(store.workspace, {"action": "restore", "id": receipt})
    assert drafts.detail(store, draft)["preview"]["can_submit"]
    result = writing_submission.submit(store, draft, request(expected_revision=2, mode="new", version=1))
    saved = next(row for row in store.objects("content") if row["id"] == result["content_id"])
    assert saved["source_ids"] == ["source", "extra"]
    assert not store.objects("content_release")


def test_optional_missing_reference_is_distinct_from_an_older_available_selection(cover_manuscript):
    store, _, _, parent = cover_manuscript
    with store.connection() as db:
        db.executemany("INSERT INTO objects VALUES (?,'source','{}','')", [(f"recent-{i}",) for i in range(101)])
    initial = options(store, from_content=parent["id"])
    assert any(row["id"] == "source" for row in initial["sources"])
    assert initial["required_source_ids"] == ["source"]
    assert not store.objects("writing_draft")
    draft = drafts.create(store, request())["id"]
    fields = dict(drafts.fields(drafts.detail(store, draft)), source_ids=["source", "gone"], title="核对引用")
    drafts.save(store, draft, request(**fields, expected_revision=1))
    panel = options(store, draft_id=draft)
    assert panel["missing_source_ids"] == ["gone"] and not panel["required_source_ids"]
    assert any(row["id"] == "source" for row in panel["sources"])
    assert not drafts.detail(store, draft)["preview"]["can_submit"]
    drafts.save(store, draft, request(**dict(fields, source_ids=["source"]), expected_revision=2))
    assert drafts.detail(store, draft)["preview"]["can_submit"]


def test_phone_withdrawal_is_independent_from_deleting_and_restoring_web_sources(lesson):
    from plugins.operations.writing_document import from_plain

    call, store, link = articles.verified(lesson)
    share = phone.record(lesson)
    phone.api(lesson, "receive", **share)
    source = save(call, link)
    entry, = phone.api(lesson)["items"]
    assert entry["source_id"] == source
    fields = dict(title="茶的产地", document=from_plain("来自已核实的公开资料。"),
                  document_version=1, source_ids=[source])
    draft = drafts.create(store, request(first_save=fields))["id"]
    phone.api(lesson, "withdraw", id=entry["id"])
    assert drafts.detail(store, draft)["preview"]["can_submit"]
    receipt = remove(store, "source", [source])
    with pytest.raises(ValueError, match="移除失效引用"):
        writing_submission.submit(store, draft, request(expected_revision=1, version=store.policy()[0]))
    assert not store.objects("content")
    change(store.workspace, {"action": "restore", "id": receipt})
    assert drafts.detail(store, draft)["preview"]["can_submit"]
    assert phone.api(lesson, "receive", **share)["state"] == "withdrawn"


def test_scheduled_source_requires_cancellation_and_restoring_does_not_reapprove(cover_manuscript):
    from plugins.operations import content_release

    store, _, _, parent = cover_manuscript
    _, _, release = support.approve(store, parent)
    with pytest.raises(ValueError, match="取消排期"):
        remove(store, "source", parent["source_ids"])
    content_release.cancel(store, parent["id"], release["revision"])
    receipt = remove(store, "source", parent["source_ids"])
    change(store.workspace, {"action": "restore", "id": receipt})
    with store.connection() as db:
        assert content_release.load(db, parent["id"])["state"] == "cancelled"
        assert not db.execute("SELECT 1 FROM actions WHERE kind='publish'").fetchone()

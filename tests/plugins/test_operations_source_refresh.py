"""Reconcile repaired public documents without carrying approval into the revision."""
import json
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from plugins.operations import content_release, source_documents
from plugins.operations.store import encoded
from tests.plugins import test_operations_content_review as support

manuscript = support.manuscript
NEW = "路线开放时间为九点，法定节假日延后到十点。"


def repair(store, text=NEW):
    source, = store.objects("source")
    policy = store.policy()[1]
    source_documents._finish_repair(store, policy, source["day"], source, source_documents.prepared(text), None)
    assert store.objects("source")[0]["text"] == text


@pytest.fixture
def review(manuscript):
    from hermes_cli import web_server

    store, _, _, draft = manuscript
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = "/api/plugins/operations/content/" + draft["id"]
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def detail():
            return client.get(path + "/details", params=scope).json()["content"]

        def call(row, preview=None, code=200, **extra):
            body = dict(action="preview", content_revision=row["content_revision"],
                        version=row["policy_version"], expected_release_revision=(row["release"] or {}).get("revision", 0))
            if preview:
                body.update(action="apply", issued=preview["issued"], review=preview["review"],
                            request_id=preview["request_id"], confirmed=[item["id"] for item in preview["changes"]])
            result = client.post(path + "/source-refresh", params=scope, json={**body, **extra})
            assert result.status_code == code, result.text
            return result.json()

        yield store, draft, detail, call


def test_repaired_source_rebinds_only_after_explicit_review_and_requires_new_approval(review):
    store, draft, detail, call = review
    assert not detail().get("source_refresh")
    repair(store)
    old = detail()
    assert old["source_refresh"] and old["material_problem"]
    preview = call(old)
    item, = preview["changes"]
    assert item["previous"] == "路线开放时间为九点" and item["current"] == NEW
    assert not store.objects("content_edit_history")
    call(old, preview, confirmed=[], code=400)
    call(old, preview, title="替换标题", code=400)
    call(old, preview, issued=preview["issued"] - 1000, code=400)
    outcome = call(old, preview)
    assert call(old, preview) == outcome
    call(old, preview, request_id=uuid4().hex, code=400)
    updated = detail()
    assert not updated.get("material_problem") and not updated.get("source_refresh")
    assert updated["content_revision"] != old["content_revision"]
    assert updated["require_operator_release"] and not updated.get("automatic_review")
    assert updated["state"] == "pending_review" and updated["manual"]
    assert updated["organization_ids"] == list(updated["source_signatures"].values())
    assert updated["organization_ids"] != old["organization_ids"]
    for name in ("title", "body", "asset_ids", "source_ids", "analysis_context"):
        assert updated.get(name) == old.get(name)
    history, = store.objects("content_edit_history")
    assert history["content"]["organization_ids"] == draft["organization_ids"]
    assert not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone()
    with pytest.raises(ValueError, match="稿件已变化"):
        support.approve(store, draft)
    assert support.approve(store, updated)[2]["reviewer"] == "human"


def newer_document(store, _draft):
    repair(store, NEW + "周末闭馆。")


def withdrawn_source(store, _draft):
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.visibility','private') WHERE kind='source'")


def missing_history(store, _draft):
    with store.connection() as db:
        db.execute("DELETE FROM objects WHERE kind='source_revision'")


def revoked_image(store, draft):
    from plugins.operations.service import revoke_asset
    revoke_asset(store, draft["asset_ids"][0])


def broken_image(store, draft):
    from plugins.operations.folder_files import immutable_file
    asset = next(item for item in store.objects("asset") if item["id"] == draft["asset_ids"][0])
    immutable_file(store, "asset", asset["file"]).write_bytes(b"broken cover")


def lost_publication(store, draft):
    with store.connection() as db:
        db.execute("""INSERT INTO actions(id,kind,state,data,created,day,version,target,result)
            VALUES ('prior','publish','unknown',?,'time',?,1,'attempt','{}')""",
            (encoded({"content": draft}), draft["day"]))


def updated_plan(store, _draft):
    version, policy = store.policy()
    store.configure(dict(policy, goal="换一份核对目标"), version)


@pytest.mark.parametrize("change", [newer_document, withdrawn_source, missing_history,
                                    revoked_image, broken_image, lost_publication, updated_plan])
def test_late_changes_keep_the_previous_manuscript_and_cover(review, change):
    store, draft, detail, call = review
    repair(store)
    old = detail()
    preview = call(old)
    change(store, draft)
    call(old, preview, code=400)
    assert not store.objects("content_edit_history")
    assert content_release.fingerprint(content_release.manuscript(store, draft["id"])) == old["content_revision"]


def test_schedule_needs_explicit_cancellation_and_arbitrary_replacements_do_not_qualify(review):
    store, draft, detail, call = review
    release = support.approve(store, draft)[2]
    repair(store)
    row = detail()
    assert not row.get("source_refresh")
    call(row, code=400)
    assert store.objects("content_release")[0]["state"] == "scheduled"
    content_release.cancel(store, draft["id"], release["revision"])
    call(row, code=400)
    current = detail()
    assert call(current)["changes"]
    with store.connection() as db:
        value = json.loads(db.execute("SELECT data FROM objects WHERE id='source'").fetchone()[0])
        value.pop("previous_revision")
        db.execute("UPDATE objects SET data=? WHERE id='source'", (encoded(value),))
    call(current, code=400)


def test_real_repair_preserves_rich_text_and_does_not_reuse_machine_approval(review, monkeypatch):
    from plugins.operations.organization import material_id
    from plugins.operations.writing_document import from_plain

    store, draft, detail, call = review
    version, policy = store.policy()
    policy["modules"]["research"] = True
    store.configure(policy, version)
    source, = store.objects("source")
    source.update(truncated=True)
    old_id = material_id(policy, source)
    document = from_plain(draft["body"])
    draft.update(organization_ids=[old_id], organized_evidence=[{"id": source["id"], "organization_id": old_id,
                 "facts": ["旧版事实"]}], automatic_review={"approved": True},
                 editor_document=document, editor_document_version=1)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(source), source["id"]))
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(draft), draft["id"]))
    assert not detail().get("source_refresh")
    fetched = []

    async def extract(urls, **kwargs):
        fetched.extend(urls)
        return json.dumps({"results": [{"url": urls[0], "content": NEW}]})

    monkeypatch.setattr("tools.web_tools.web_extract_tool", extract)
    source_documents.repair_sources(store, store.policy()[1], draft["day"], [source])
    row = detail()
    preview = call(row)
    assert preview["changes"][0]["was_incomplete"]
    call(row, preview)
    saved = detail()
    assert saved["editor_document"] == document
    assert not saved.get("automatic_review")
    assert "旧版事实" not in json.dumps(saved["organized_evidence"], ensure_ascii=False)
    assert fetched == [source["url"]] and not store.objects("content_release")


def test_successive_repairs_compare_with_the_cited_edition_and_keep_unrelated_evidence(review):
    from plugins.operations.content_versions import create

    store, draft, detail, call = review
    extra = store.put("source", {"title": "车站", "text": "南站有直达班车"})
    create(store, draft["id"], dict(request_id="link-second", version=1,
           content_revision=content_release.fingerprint(draft), source_ids=["source", extra]))
    before = detail()
    source = next(row for row in store.objects("source") if row["id"] == "source")
    for text in (NEW, NEW + "周末提前闭馆。"):
        source_documents._finish_repair(store, store.policy()[1], source["day"], source,
                                        source_documents.prepared(text), None)
        source = next(row for row in store.objects("source") if row["id"] == "source")
    old = detail()
    preview = call(old)
    change, = preview["changes"]
    assert change["previous"] == "路线开放时间为九点" and change["current"].endswith("周末提前闭馆。")
    call(old, preview)
    updated = detail()
    assert updated["organized_evidence"][1] == before["organized_evidence"][1]
    assert updated["source_ids"] == before["source_ids"]


def test_reapproval_after_repair_uses_new_sources_once_and_only_rechecks_a_lost_result(review, monkeypatch):
    from datetime import UTC, datetime
    from plugins.operations import publication_plan, review_queue
    from plugins.operations.store import Store
    from tests.plugins.test_operations_publication_completion import matched, verify
    from tests.plugins.test_operations_publication_waiting import overdue

    store, draft, detail, call = review
    repair(store)
    stale = detail()
    call(stale, call(stale))
    current = detail()
    assert not publication_plan.publish_due(store, datetime.now(UTC))
    release = overdue(store, current)
    assert release["source_signatures"] == current["source_signatures"]
    sent = support.desktop(store, monkeypatch, state="submitted")
    reopened = Store(store.path, workspace=store.workspace, scope=store.scope)
    assert publication_plan.publish_due(reopened, datetime.now(UTC))
    payload = sent[0]["payload"]["content"]
    assert payload["asset_ids"] == draft["asset_ids"]
    assert payload["organization_ids"] == current["organization_ids"]
    action = verify(reopened, dict(state="unknown", error_code="BROWSER_UNAVAILABLE", error="网页断开",
                                   dispatch_state="read_only", submitted=False))
    assert not publication_plan.publish_due(reopened, datetime.now(UTC))
    repair(store, NEW + "另行通知。")
    call(detail(), code=400)
    review_queue.request_check(reopened, action)
    assert verify(reopened, matched()) == action
    assert len(sent) == 1
    with reopened.connection() as db:
        assert content_release.load(db, draft["id"])["state"] == "published"
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM commands WHERE kind='verify'").fetchone()[0] == 2

"""Removing library entries does not withdraw an existing article's edition."""

import pytest

from plugins.operations import content_library, content_release, publication_sources, writing_drafts, writing_submission
from plugins.operations.content import check_content
from plugins.operations.recycle import change
from plugins.operations.store import encoded
from tests.plugins import test_operations_content_review as support
from tests.plugins.test_operations_recycle_materials import remove
from tests.plugins.test_operations_writing import request

manuscript = support.manuscript


@pytest.mark.parametrize("kind", ["source", "organized"])
@pytest.mark.parametrize("purge", [False, True])
def test_approved_edition_survives_library_cleanup_and_edits(manuscript, kind, purge):
    store, policy, _, parent = manuscript
    signatures = content_release.validate(store, parent)
    receipt = remove(store, kind, parent["source_ids" if kind == "source" else "organization_ids"])
    if purge:
        change(store.workspace, {"action": "purge", "id": receipt, "confirmed": True})
    card, = content_library.listing(store, compact=True)["content"]
    assert not card.get("material_problem")
    if purge and kind == "source":
        with store.connection() as db:
            proof = db.execute("SELECT data FROM objects WHERE id='source'").fetchone()[0]
            assert "路线开放时间" not in proof and "https://" not in proof
    assert card["source_signatures"] == signatures
    assert not content_library.detail(store, parent["id"])["content"].get("material_problem")
    draft = writing_drafts.create(store, request(from_content=parent["id"]))["id"]
    data = writing_drafts.detail(store, draft)
    assert data["preview"]["can_submit"], data["preview"]
    assert not writing_drafts.editor_choices(store, draft, None, None)["missing_source_ids"]
    writing_drafts.save(store, draft, request(**{**writing_drafts.fields(data), "title": "早上几点出发"}, expected_revision=1))
    submitted = writing_submission.submit(store, draft, request(expected_revision=2, version=1))
    assert submitted["content_id"] == parent["id"]
    edited = content_release.manuscript(store, parent["id"])
    assert edited["source_ids"] == parent["source_ids"]
    due, _, release = support.approve(store, edited)
    assert release["source_signatures"] == signatures
    store.execution_now = due
    action = dict(kind="publish", content=edited, account_id="me", release_revision=release["revision"])
    with store.connection() as db:
        assert content_release.authorization(store, db, action, 1, policy)
        with pytest.raises(ValueError):
            publication_sources.snapshot(db, policy, {"source_ids": parent["source_ids"]})
    from plugins.operations.content import content_digest
    assert store.reserve_action(action | {"target": content_digest(edited)}, 1)


@pytest.mark.parametrize("change_fields", [{"revoked": True}, {"visibility": "private"}, {"text": "改过正文"}, {"truncated": True}])
def test_cleanup_does_not_bypass_revocation_or_edition_checks(manuscript, change_fields):
    store, _, _, parent = manuscript
    item = store.objects("source")[0]
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded({**item, **change_fields}), item["id"]))
    receipt = remove(store, "source", parent["source_ids"])
    with pytest.raises(ValueError):
        content_release.validate(store, parent)
    change(store.workspace, {"action": "purge", "id": receipt, "confirmed": True})
    with pytest.raises(ValueError):
        content_release.validate(store, parent)


def test_already_deleted_source_keeps_its_old_signature_through_real_permit(manuscript):
    from plugins.operations import login_status
    from tests.plugins.test_operations_publication_waiting import overdue
    from tests.plugins.test_operations_write_attempts import grant, poll

    store, _, _, draft = manuscript
    remove(store, "source", draft["source_ids"])
    release = overdue(store, draft)
    store.claim("web", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", worker="web", state="logged_in", account_id="me"))
    action = dict(kind="publish", content=draft, account_id="me", target="draft", release_revision=release["revision"])
    assert store.reserve_action(action, 1)
    command = poll(store)["command"]
    assert command["kind"] == "publish"
    assert grant(store, command)["operation"] == "publish.post"


def test_recheck_uses_only_saved_notes_and_does_not_reopen_deleted_text(manuscript, monkeypatch):
    from plugins.operations import content

    store, policy, day, draft = manuscript
    draft["organized_evidence"][0].update(summary="成稿时摘录的路线信息", facts=["九点开放"])
    remove(store, "source", draft["source_ids"])
    inputs = []

    def check(_store, _policy, _day, _instruction, data, **kwargs):
        inputs.append(data["sources"])
        return {"pass": True, "reason": "已检查"}

    monkeypatch.setattr(content, "generate", check)
    check_content(store, policy, day, 1, draft, store.objects("source"))
    source, = inputs[0]
    assert source["retained_summary"] and source["source_truncated"]
    assert "成稿时摘录" in source["text"] and "路线开放时间为九点" not in source["text"]
    assert not store.objects("source")


def test_recycled_reference_cannot_be_reused_by_a_new_draft_or_a_blocked_url(manuscript):
    store, policy, _, parent = manuscript
    remove(store, "source", parent["source_ids"], block=True)
    with pytest.raises(ValueError):
        content_release.validate(store, parent)
    with store.connection() as db:
        with pytest.raises(ValueError):
            publication_sources.document(db, policy, "source")
    assert content_library.listing(store, compact=True)["content"][0]["material_problem"]

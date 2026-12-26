"""An unchanged manuscript cannot borrow a newer or withdrawn source."""
import json

import pytest
from starlette.testclient import TestClient

from plugins.operations import automatic_review, content_release, login_status
from plugins.operations.store import encoded
from tests.plugins import test_operations_content_review as support
from tests.plugins.test_operations_automatic_review import configure, good
from tests.plugins.test_operations_publication_waiting import overdue
from tests.plugins.test_operations_write_attempts import grant, poll

manuscript = support.manuscript


def change(store, **fields):
    with store.connection() as db:
        raw = db.execute("SELECT data FROM objects WHERE kind='source' AND id='source'").fetchone()[0]
        db.execute("UPDATE objects SET data=? WHERE id='source'", (encoded({**json.loads(raw), **fields}),))


@pytest.mark.parametrize('fields', [
    {"visibility": "private"}, {"revoked": True}, {"debug_id": "another-session"},
    {"scope_topic": "另一个主题"}, {"truncated": True},
])
def test_live_source_eligibility_is_checked_after_approval_and_on_review(manuscript, fields):
    store, policy, _, draft = manuscript
    due, _, release = support.approve(store, draft)
    store.execution_now = due
    action = dict(kind="publish", content=draft, account_id="me", release_revision=release["revision"])
    with store.connection() as db:
        assert content_release.authorization(store, db, action, 1, policy)
    change(store, **fields)
    with store.connection() as db:
        assert not content_release.authorization(store, db, action, 1, policy)
    with pytest.raises(ValueError, match="来源|资料"):
        content_release.review(store, draft["id"], dict(version=1, expected_revision=1,
                               content_revision=content_release.fingerprint(draft)))


def test_late_withdrawal_does_not_issue_a_write_permit(manuscript):
    store, _, _, draft = manuscript
    release = overdue(store, draft)
    store.claim("web", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", worker="web", state="logged_in", account_id="me"))
    action = dict(kind="publish", content=draft, account_id="me", target="draft", release_revision=release["revision"])
    assert store.reserve_action(action, 1)
    command = poll(store)["command"]
    assert command["kind"] == "publish"
    change(store, visibility="private")
    with pytest.raises(ValueError):
        grant(store, command)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()
        assert not db.execute("SELECT 1 FROM operator.submissions").fetchone()


def test_automatic_pass_is_not_recorded_if_the_source_changes_during_visual_review(manuscript, monkeypatch):
    store, _, _, draft = manuscript
    settings = configure(store)
    monkeypatch.setattr("plugins.operations.content.check_content", lambda *_: good("text"))

    def revise(*args):
        change(store, text="路线改为十点开放")
        return good("visual")

    monkeypatch.setattr("plugins.operations.visual_review.for_content", revise)
    with pytest.raises(ValueError, match="来源|资料"):
        automatic_review.evaluate(store, draft, settings, recheck=True)
    assert not content_release.manuscript(store, draft["id"]).get("automatic_review")


def test_legacy_card_confirms_the_public_sources_the_operator_actually_saw(manuscript, monkeypatch):
    from hermes_cli import web_server
    store, _, _, draft = manuscript
    for key in ("organization_ids", "organized_evidence"):
        draft.pop(key, None)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(draft), draft["id"]))
    monkeypatch.setattr("plugins.operations.runtime.ensure_schedule", lambda *_: None)
    base = "/api/plugins/operations"
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    path = base + "/content/" + draft["id"]
    params = dict(**scope, compact=True, record=draft["id"])
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        old = client.get(base + "/library/content", params=params).json()["content"][0]
        body = dict(version=old["policy_version"], expected_revision=0, content_revision=old["content_revision"])
        assert "路线开放时间" not in json.dumps(old["source_signatures"], ensure_ascii=False)
        change(store, text="路线改为十点开放")
        for extra in ({}, {"confirmed_sources": old["source_signatures"]}):
            assert client.post(path + "/approve", params=scope, json={**body, **extra}).status_code == 400
        current = client.get(path + "/details", params=scope).json()["content"]
        assert current["source_signatures"] != old["source_signatures"]
        approved = client.post(path + "/approve", params=scope, json={**body, "confirmed_sources": current["source_signatures"]})
        assert approved.status_code == 200, approved.text
        assert approved.json()["source_signatures"] == current["source_signatures"]
        change(store, text="临时调整开放时间")
        for compact in (True, False):
            rows = client.get(base + "/library/content", params=dict(params, compact=compact)).json()["content"]
            assert "来源" in rows[0]["material_problem"]
        assert "来源" in client.get(path + "/details", params=scope).json()["content"]["material_problem"]


def test_an_approval_with_no_record_of_a_cited_edition_cannot_authorize_it(manuscript):
    store, policy, _, draft = manuscript
    for key in ("organization_ids", "organized_evidence"):
        draft.pop(key, None)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(draft), draft["id"]))
    due, _, release = support.approve(store, draft)
    store.execution_now = due
    action = dict(kind="publish", content=draft, account_id="me", release_revision=release["revision"])
    with store.connection() as db:
        assert content_release.authorization(store, db, action, 1, policy)
        db.execute("UPDATE objects SET data=json_remove(data,'$.source_signatures') WHERE kind='content_release'")
        assert not content_release.authorization(store, db, action, 1, policy)


def test_waiting_release_cannot_claim_the_next_slot_after_source_withdrawal(manuscript):
    from datetime import datetime, UTC
    from plugins.operations import account_calendar

    store, _, _, draft = manuscript
    calendar = account_calendar.configure(store, {"account": store.scope["account"], "revision": 0,
        "timezone": "Asia/Shanghai", "limit": 0, "mode": "delay", "slots": [], "delay_minutes": 5})
    release = content_release.review(store, draft["id"], dict(version=1, expected_revision=0,
                                    content_revision=content_release.fingerprint(draft)))
    assert release["state"] == "waiting_slot"
    change(store, revoked=True)
    account_calendar.configure(store, {**calendar, "limit": 1})
    account_calendar.drain(store, datetime.now(UTC))
    with store.connection() as db:
        current = content_release.load(db, draft["id"])
        assert current["state"] == "needs_attention" and not current["publish_at"]
        assert "来源" in current["detail"]


def test_incomplete_article_stops_at_writing_preview_and_training_selection(manuscript):
    from plugins.operations import writing_drafts, writing_submission
    from plugins.operations.training import materials

    store, policy, _, draft = manuscript
    identity = writing_drafts.create(store, {"from_content": draft["id"], "request_id": "preview"})["id"]
    data = writing_drafts.detail(store, identity)
    assert writing_submission.preview(store, data)["can_submit"]
    change(store, truncated=True)
    check = writing_submission.preview(store, data)
    assert not check["can_submit"] and "不完整" in str(check["issues"])
    with store.connection() as db, pytest.raises(ValueError, match="不完整"):
        materials.source(db, policy, "source")


def test_cached_approval_cannot_be_reused_or_scheduled_on_private_evidence(manuscript, monkeypatch):
    from plugins.operations import automatic_schedule, content_library

    store, _, _, draft = manuscript
    settings = configure(store)
    monkeypatch.setattr("plugins.operations.content.check_content", lambda *_: good("text"))
    monkeypatch.setattr("plugins.operations.visual_review.for_content", lambda *_: good("visual"))
    approved = automatic_review.evaluate(store, draft, settings, recheck=True)
    assert approved["approved"]
    current = content_release.manuscript(store, draft["id"])
    change(store, visibility="private")
    with pytest.raises(ValueError, match="来源"):
        automatic_review.evaluate(store, current, settings)
    assert automatic_schedule.schedule_one(store, draft["id"]) is None
    card = content_library.listing(store, compact=True)["content"][0]
    assert not card["automatic_review"]["approved"] and card["material_problem"]
    assert not store.objects("content_release")


def test_adding_a_reference_to_a_legacy_manual_manuscript_keeps_both_editions(manuscript):
    from plugins.operations import content_versions

    store, policy, _, draft = manuscript
    draft["manual"] = True
    draft.pop("organization_ids", None)
    draft.pop("organized_evidence", None)
    other = store.put("source", dict(scope_topic=policy["topic"], title="第二条路线", text="东门十点开放"))
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(draft), draft["id"]))
    content_versions.create(store, draft["id"], dict(request_id="add-reference", version=1,
                            content_revision=content_release.fingerprint(draft), source_ids=["source", other]))
    edited = content_release.manuscript(store, draft["id"])
    assert {row["id"] for row in edited["organized_evidence"]} == {"source", other}
    change(store, text="九点不再开放")
    with pytest.raises(ValueError, match="来源"):
        support.approve(store, edited)

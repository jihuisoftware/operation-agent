"""Page changes must stay discoverable without mutating unstarted approved releases."""

from datetime import date, timedelta

import pytest
from starlette.testclient import TestClient

from plugins.operations import content_library, content_release, manual_schedule, publication_plan, runtime
from plugins.operations.execution import layout_holds
from plugins.operations.store import Store
from tests.plugins import test_operations_comment_receipts as comments
from tests.plugins import test_operations_content_review as reviews
from tests.plugins import test_operations_write_attempts as writes

claimed = comments.claimed
manuscript = reviews.manuscript
topic = writes.topic


def test_schedule_and_filtered_publications_reference_the_original_hold_across_pages(topic):
    command = writes.poll(topic)["command"]
    writes.grant(topic, command)
    topic.acknowledge(command["id"], "web", {
        "state": "unknown", "error_code": "PUBLISH_LAYOUT_CHANGED", "error": "控件已变化",
        "submitted": True, "dispatch_state": "submission_started",
    }, write_attempt=command["write_attempt"])
    with topic.connection() as db:
        identity, day = db.execute("SELECT id,day FROM actions WHERE kind='publish'").fetchone()
    expected = {"action_id": identity, "day": day, "pending": True}
    listing = content_library.listing
    assert listing(topic, filter="pending", compact=True)["layout_review"] == expected
    hidden = listing(topic, filter="published", compact=True, before=1, status="published")
    assert not hidden["actions"] and hidden["layout_review"] == expected
    assert "layout_review" not in listing(topic, filter="drafts", compact=True)
    target = listing(topic, filter="published", compact=True, record=identity)
    assert [r["id"] for r in target["actions"]] == [identity]
    other = topic.workspace.create("未暂停的主题", business=topic.scope["business_id"])
    separate = topic.workspace.store(topic.scope["business_id"], other["topic_id"])
    assert not listing(separate, filter="published", compact=True).get("layout_review")


def test_comment_review_is_independent_of_the_cursor_and_disappears_after_recovery(claimed):
    from hermes_cli import web_server

    store, identity, command = claimed
    comments.ack(store, command, {"state": "blocked", "error_code": "COMMENT_LAYOUT_CHANGED",
                                 "error": "发送控件已变化", "submitted": False, "dispatch_state": "read_only"})
    params = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    url = "/api/plugins/operations/library/interactions"
    action = "/api/plugins/operations/actions/" + identity
    with store.connection() as db:
        day = db.execute("SELECT day FROM actions WHERE id=?", (identity,)).fetchone()[0]
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get(url, params={**params, "before": 1, "filter": "comment"}).json()
        assert not response["actions"]
        assert response["layout_review"] == {"action_id": identity, "day": day, "pending": False}
        replies = client.get(url, params={**params, "filter": "reply"}).json()
        assert not replies.get("layout_review") and identity not in str(replies)
        original = client.get(url, params={**params, "record": identity, "filter": "comment"}).json()
        assert [r["id"] for r in original["actions"]] == [identity]
        detail = client.get(action + "/detail", params=params).json()
        body = {"review": detail["comment_hold"]["review"]}
        assert client.post(action + "/resume-comments", params=params, json=body).status_code == 200
        assert not client.get(url, params={**params, "filter": "comment"}).json().get("layout_review")


@pytest.mark.parametrize("attempt", ["immediate", "due", "claim"])
def test_hold_keeps_unstarted_schedule_and_revision_until_operator_recovery(manuscript, monkeypatch, attempt):
    store, _, day, draft = manuscript
    due, _, release = reviews.approve(store, draft)
    seen = reviews.desktop(store, monkeypatch)
    with store.connection() as db:
        original = content_release.load(db, draft["id"])
        prior_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        db.execute("INSERT INTO actions VALUES ('other',?,1,'publish','other','blocked','{}','{}',?)",
                   (prior_day, prior_day))
    store.put("block", {"kind": "publish", "version": 1, "error_code": "PUBLISH_LAYOUT_CHANGED",
                        "action_id": "other"}, "publish-layout:other")
    reopened = Store(store.path, workspace=store.workspace, scope=store.scope)
    slot = f"content-release:{draft['id']}:{release['revision']}"
    if attempt == "immediate":
        with pytest.raises(ValueError, match="暂停"):
            manual_schedule.publish_now(reopened, draft["id"], {
                "expected_revision": release["revision"], "content_revision": release["content_revision"]})
    elif attempt == "claim":
        assert not reopened.start_run(day, "publish", slot, 1)
    else:
        assert not publication_plan.publish_due(reopened, due + timedelta(seconds=1))
    with store.connection() as db:
        assert content_release.load(db, draft["id"]) == original
        assert not db.execute("SELECT 1 FROM runs WHERE slot=?", (slot,)).fetchone()
        assert not db.execute("SELECT 1 FROM events WHERE kind='publication_now_requested'").fetchone()
        action = db.execute("SELECT * FROM actions WHERE id='other'").fetchone()
        hold = layout_holds.review(reopened, db, action)
    layout_holds.resume(reopened, "other", "publish", {"review": hold["review"]})
    assert not seen
    runtime.tick(reopened, due + timedelta(seconds=2), scheduled=True)
    with store.connection() as db:
        finished = content_release.load(db, draft["id"])
        assert finished['state'] == 'published', finished.get("detail")
    runtime.tick(reopened, due + timedelta(seconds=3), scheduled=True)
    assert [c["payload"]["content"]["id"] for c in seen] == [draft["id"]]
    assert seen[0]["payload"]["release_revision"] == original["revision"]

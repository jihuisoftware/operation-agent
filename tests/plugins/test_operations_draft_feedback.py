"""A phone can mark the displayed text, never approve, rewrite or dispatch it."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import uuid4

import pytest

from plugins.operations import content_library, content_release, phone_drafts
from tests.plugins import test_operations_content_review as reviews
from tests.plugins import test_operations_phone_drafts as previews

draft = previews.draft
manuscript = reviews.manuscript


def mark(store, choice, **overrides):
    approval = phone_drafts.handle(store, choice)
    viewed = phone_drafts.handle(store, {**choice, "action": "read", "review": approval["review"]})
    digest = sha256((viewed["title"] + "\n" + viewed["body"]).encode()).hexdigest()
    return {**choice, "action": "feedback", "review": approval["review"], "digest": digest,
            "line": "1", "reason": "verify", **overrides}


def test_feedback_is_private_idempotent_and_bound_to_the_displayed_revision(draft):
    store, choice = draft
    message = mark(store, choice, line="2", reason="shorten")
    lookup = {**message, "action": "feedback_receipt"}
    assert phone_drafts.handle(store, lookup) == {"state": "unknown"}
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: phone_drafts.handle(store, message), range(2)))
    assert results == [{"state": "saved"}] * 2
    assert phone_drafts.handle(store, lookup) == {"state": "saved"}
    with pytest.raises(ValueError):
        phone_drafts.handle(store, {**message, "reason": "tone"})
    card, = content_library.listing(store, filter="drafts", compact=True)["content"]
    feedback = card["phone_feedback"]
    assert feedback["items"] == [{"line": 2, "reason": "精简文字"}]
    assert len(feedback["version"]) == 64 and card["content_revision"] == choice["revision"]
    detail = content_library.detail(store, choice["id"])["content"]
    assert detail["phone_feedback"] == feedback
    assert detail["require_operator_release"] is True
    with store.connection() as db:
        row, = db.execute("SELECT id,data FROM objects WHERE kind='phone_feedback'").fetchall()
        for private in (choice["event"], choice["device"], message["review"], message["digest"], "带一本书"):
            assert private not in str(tuple(row))
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone()
    previews.edit(store, choice["id"], feedback["version"])
    assert not content_library.detail(store, choice["id"])["content"].get("phone_feedback")
    with pytest.raises(ValueError):
        phone_drafts.handle(store, message)


@pytest.mark.parametrize("patch", [{"line": "-1"}, {"line": "3"}, {"line": "01"}, {"line": 1},
                                   {"reason": "approve"}, {"text": "任意文字"}, {"device": "b" * 64},
                                   {"digest": "c" * 64}, {"event": str(uuid4())}])
def test_rejects_unknown_markers_or_changed_preview_before_recording(draft, patch):
    store, choice = draft
    message = mark(store, choice)
    with pytest.raises(ValueError):
        phone_drafts.handle(store, {**message, **patch})
    assert not store.objects("phone_feedback")


@pytest.mark.parametrize("change", [previews.edit, previews.schedule, previews.takeover,
                                    previews.pause, previews.switch_topic, previews.remove_draft])
def test_stale_phone_review_cannot_mark_a_replacement_or_already_scheduled_draft(draft, change):
    store, choice = draft
    message = mark(store, choice)
    change(store, choice["id"])
    with pytest.raises(ValueError):
        phone_drafts.handle(store, message)
    assert not store.objects("phone_feedback")


def test_review_requires_latest_phone_marks_and_late_marks_cannot_change_the_approval(manuscript):
    store, _, _, content = manuscript
    revision = content_release.fingerprint(content)
    choice = {"action": "prepare", "account": store.scope["account"], "epoch": store.scope["run_epoch"],
              "id": content["id"], "revision": revision, "device": "e" * 64, "event": str(uuid4())}
    first = mark(store, choice, line="0", reason="tone")
    second = mark(store, {**choice, "device": "b" * 64, "event": str(uuid4())})
    late = mark(store, {**choice, "event": str(uuid4())})
    phone_drafts.handle(store, first)
    approval = {"version": store.policy()[0], "content_revision": revision, "expected_revision": 0}
    with pytest.raises(ValueError, match="手机"):
        content_release.review(store, content["id"], approval)
    card, = content_library.listing(store, filter="drafts", compact=True)["content"]
    stale = card["phone_feedback"]["version"]
    phone_drafts.handle(store, second)
    with pytest.raises(ValueError, match="手机"):
        content_release.review(store, content["id"], {**approval, "feedback_version": stale})
    with pytest.raises(ValueError, match="人工|用户|手机"):
        content_release.review(store, content["id"], approval, automatic={})
    assert not store.objects("content_release")
    fresh = content_library.detail(store, content["id"])["content"]["phone_feedback"]
    assert fresh["version"] != stale and len(fresh["items"]) == 2
    result = content_release.review(store, content["id"], {**approval, "feedback_version": fresh["version"]})
    assert result["reviewer"] == "human" and result["state"] == "scheduled"
    with pytest.raises(ValueError):
        phone_drafts.handle(store, late)
    with store.connection() as db:
        assert content_release.load(db, content["id"])["revision"] == result["revision"]
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_cancelling_a_schedule_does_not_reactivate_the_previous_phone_display(draft):
    store, choice = draft
    old = mark(store, choice)
    store.put("content_release", {"state": "cancelled", "revision": 2}, "content-release:" + choice["id"])
    with pytest.raises(ValueError):
        phone_drafts.handle(store, old)


def test_writer_can_reopen_exact_phone_marks_without_copying_or_retargeting_them(draft):
    from plugins.operations import writing_drafts
    from tests.plugins.test_operations_writing import request
    from tests.plugins.test_operations_writing_sources import options

    store, choice = draft
    source = {"from_content": choice["id"], "from_revision": choice["revision"]}
    original = writing_drafts.start(store, choice["id"])
    identity = writing_drafts.create(store, request(**source))["id"]
    copied = writing_drafts.create(store, request(copy_from=identity))["id"]
    assert "phone_feedback" not in options(store, draft_id=identity)
    phone_drafts.handle(store, mark(store, choice, line="2", reason="tone"))
    opened = options(store, **source)["phone_feedback"]
    assert opened == options(store, draft_id=identity)["phone_feedback"]
    assert opened["id"] == choice["id"] and opened["revision"] == choice["revision"]
    assert opened["body"] == "周日见。\n带一本书 📚"
    assert opened["items"] == [{"line": 2, "reason": "调整语气"}]
    assert not any(value in str(opened) for value in (choice["device"], choice["event"], "不展示内部资料"))
    assert "phone_feedback" not in options(store, draft_id=copied)
    assert "phone_feedback" not in writing_drafts.detail(store, identity)
    assert writing_drafts.start(store, choice["id"]) == original
    previews.edit(store, choice["id"], opened["version"])
    assert "phone_feedback" not in options(store, draft_id=identity)
    assert "phone_feedback" not in options(store, **source)
    assert "phone_feedback" not in options(store, from_content=choice["id"])


def test_recovery_keeps_saved_marks_but_not_old_receivers_and_purge_erases_them(draft):
    from tests.plugins.test_operations_recycle import change, move, target

    store, choice = draft
    ready = mark(store, choice)
    stale = mark(store, {**choice, "event": str(uuid4())})
    assert phone_drafts.handle(store, ready) == {"state": "saved"}
    item = target(store, kind="works", items=[{"kind": "content", "id": choice["id"]}])
    receipt = move(store.workspace, **item)
    change(store.workspace, {"action": "restore", "id": receipt})
    with pytest.raises(ValueError):
        phone_drafts.handle(store, stale)
    assert len(content_library.detail(store, choice["id"])["content"]["phone_feedback"]["items"]) == 1
    receipt = move(store.workspace, **item)
    change(store.workspace, {"action": "purge", "id": receipt, "confirmed": True})
    assert not store.objects("phone_feedback")

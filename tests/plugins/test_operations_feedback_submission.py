"""Only an explicit review can retire phone marks when replacing the words of an existing manuscript."""

from uuid import uuid4

import pytest

from plugins.operations import content_library, content_release, content_revision, content_versions
from plugins.operations import phone_drafts, writing_drafts, writing_submission
from plugins.operations.outcomes import StageSkipped
from tests.plugins import test_operations_content_review as support
from tests.plugins.test_operations_draft_feedback import mark
from tests.plugins.test_operations_writing import edit, request

manuscript = support.manuscript


def annotate(store, parent, line="1"):
    choice = {"action": "prepare", "account": store.scope["account"], "epoch": store.scope["run_epoch"],
              "id": parent["id"], "revision": content_release.fingerprint(parent),
              "device": "a" * 64, "event": str(uuid4())}
    phone_drafts.handle(store, mark(store, choice, line=line))
    return content_library.detail(store, parent["id"])["content"]["phone_feedback"]


def test_update_rejects_unseen_and_late_feedback_but_keeps_the_saved_edit(manuscript, monkeypatch):
    store, _, _, parent = manuscript
    draft = edit(store, parent, "修订后的路线")
    payload = {"version": 1, "expected_revision": 2}
    first = annotate(store, parent)
    with monkeypatch.context() as guard:
        guard.setattr(writing_submission, "build", lambda *_: pytest.fail("核对前不能生成封面"))
        with pytest.raises(ValueError, match="手机"):
            writing_submission.submit(store, draft, request(**payload))
    assert "feedback" not in writing_drafts.detail(store, draft)["submission_target"]
    target = writing_drafts.detail(store, draft, review_changes=True)["submission_target"]
    assert target["feedback"]["version"] == first["version"]
    assert target["feedback"]["items"] == [{"line": 1, "reason": "核对事实", "original": parent["body"]}]
    update = {**payload, "mode": "update", "target_revision": target["revision"]}
    build = writing_submission.build

    def concurrent(*args, **kwargs):
        result = build(*args, **kwargs)
        annotate(store, parent, "0")
        return result

    with monkeypatch.context() as scope:
        scope.setattr(writing_submission, "build", concurrent)
        with pytest.raises(ValueError, match="手机"):
            writing_submission.submit(store, draft, request(**update, feedback_version=first["version"]))
    assert content_release.manuscript(store, parent["id"])["title"] == parent["title"]
    assert not store.objects("content_edit_history")
    assert not store.objects("content_release")
    assert writing_drafts.detail(store, draft)["title"] == "修订后的路线"
    fresh = writing_drafts.detail(store, draft, review_changes=True)["submission_target"]["feedback"]
    assert len(fresh["items"]) == 2
    accepted = request(**update, feedback_version=fresh["version"])
    result = writing_submission.submit(store, draft, accepted)
    assert result["updated_in_place"] and result["content_id"] == parent["id"]
    assert writing_submission.submit(store, draft, accepted) == result
    assert len(store.objects("content_edit_history")) == 1
    assert not content_library.detail(store, parent["id"])["content"].get("phone_feedback")
    assert not store.objects("content_release")


def test_cover_only_and_rich_format_changes_keep_feedback_on_unchanged_text(manuscript):
    store, _, _, parent = manuscript
    first = annotate(store, parent)
    draft = writing_drafts.create(store, request(from_content=parent["id"]))["id"]
    result = writing_submission.submit(store, draft, request(expected_revision=1, version=1))
    current = content_library.detail(store, parent["id"])["content"]
    assert result["content_revision"] != content_release.fingerprint(parent)
    assert current["phone_feedback"]["items"] == first["items"]
    assert current["phone_feedback"]["version"] != first["version"]
    assert current["require_operator_release"] is True
    assert len(store.objects("phone_feedback")) == 1
    with pytest.raises(ValueError, match="手机"):
        content_release.review(store, parent["id"], {"version": 1, "expected_revision": 0,
            "content_revision": current["content_revision"], "feedback_version": first["version"]})


def test_alternate_edit_paths_cannot_replace_marked_text_and_new_copy_keeps_the_original(manuscript):
    store, _, _, parent = manuscript
    draft = edit(store, parent, "另存的路线")
    first = annotate(store, parent)
    change = {"version": 1, "content_revision": content_release.fingerprint(parent), "title": "自动替换"}
    with pytest.raises(ValueError, match="手机"):
        content_versions.create(store, parent["id"], request(**change))
    with pytest.raises(ValueError, match="手机"):
        content_revision.replace_revision(store, parent, {**parent, "title": "自动替换"}, 1)
    with pytest.raises(StageSkipped, match="手机"):
        content_revision.reserve(store, parent, 1)
    result = writing_submission.submit(store, draft, request(expected_revision=2, version=1, mode="new"))
    assert result["content_id"] != parent["id"]
    assert content_library.detail(store, parent["id"])["content"]["phone_feedback"] == first
    assert "phone_feedback" not in content_library.detail(store, result["content_id"])["content"]
    assert not store.objects("content_release")


def test_same_text_keeps_the_original_marks_across_multiple_cover_updates_and_a_later_phone(manuscript):
    from tests.plugins.test_operations_designer import image

    store, _, _, parent = manuscript
    first = annotate(store, parent)
    cover = store.add_asset("new.png", image(), True)
    response = content_versions.create(store, parent["id"], request(
        version=1, content_revision=content_release.fingerprint(parent), asset_ids=[cover]))
    assert response["id"] == parent["id"]
    current = content_release.manuscript(store, parent["id"])
    after = content_library.detail(store, parent["id"])["content"]["phone_feedback"]
    assert after["items"] == first["items"] and after["version"] != first["version"]
    second = annotate(store, current, "0")
    assert len(second["items"]) == 2 and len(store.objects("phone_feedback")) == 2
    change = request(version=1, content_revision=content_release.fingerprint(current),
                     asset_ids=parent["asset_ids"])
    content_versions.create(store, parent["id"], change)
    assert content_library.detail(store, parent["id"])["content"]["phone_feedback"]["items"] == second["items"]
    assert len(store.objects("phone_feedback")) == 2

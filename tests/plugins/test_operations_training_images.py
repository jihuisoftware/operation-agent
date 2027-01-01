"""Images selected for a private exercise are bound in order at its one human-review handoff."""
import pytest

from plugins.operations import model, service as operations
from plugins.operations.training import book, service, submission
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_creative_training as support
from tests.plugins.operations_support import approved_image
from tests.plugins.test_operations_creative_preview import image
from tests.plugins.test_operations_topic_training import client, start
from tests.plugins.test_operations_training import act, request

ready = support.ready


def exercise(store):
    locked = approved_image(store)
    support.lock(store, locked)
    result = service.mutate(store, start(support.launch(store)))
    return result["selected"], locked


def command(store, version, ids):
    page = book.catalog(store, support.SITE)
    versions = {row["id"]: row["edition"] for row in page["images"]}
    return request(store, "submit_images", version_id=version, source="", confirmed=True,
                   images=[dict(id=key, edition=versions[key]) for key in ids])


def test_http_order_and_first_image_survive_submission_and_idempotent_replay(ready, monkeypatch):
    store, calls = ready
    version, locked = exercise(store)
    ordered = [image(store, "red"), locked, image(store, "blue")]
    monkeypatch.setattr(model, "generate", lambda *args, **kw: pytest.fail("配图不应调用模型"))
    with client(store) as call:
        menu = call("/writing-training")
        assert menu["image_limit"] == 18 and len(menu["images"]) == 3
        data = command(store, version, ordered)
        submitted = call("/writing-training", data)
        receipt = submitted["sessions"][0]["versions"][0]["handoff"]
        assert call("/writing-training", data)["stamp"] == submitted["stamp"]
        call("/writing-training", dict(data, images=data["images"][::-1]), 409)
        call("/writing-training", command(store, version, ordered[::-1]), 409)
        saved = call(f"/content/{receipt}/details")["content"]
    assert len(calls) == 1 and len(store.objects("content")) == 1
    assert saved["asset_ids"] == ordered and saved["selected_topic"]["creative_brief"]["asset_id"] == locked
    assert saved["require_operator_release"] and saved["state"] == "pending_review"
    assert all(row["edition"] not in str(saved) for row in data["images"])
    assert not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_missing_duplicate_unconfirmed_or_stale_images_never_submit_a_partial_gallery(ready):
    store, _ = ready
    version, locked = exercise(store)
    second = image(store, "blue")
    data = command(store, version, [locked, second])
    a, b = data["images"]
    for rows in ([], [b], [a, b, a], [a] * 19, [a, {"id": second}], [a, dict(b, edition=a["edition"])],
                 [a, dict(b, id="outside")], [a, {}], [a, 3]):
        with pytest.raises(ValueError):
            service.mutate(store, dict(data, images=rows))
    for changes in (dict(confirmed=False), dict(cover=second), dict(action="submit", cover=locked)):
        with pytest.raises(ValueError):
            service.mutate(store, dict(data, **changes))
    assert not store.objects("content")
    assert not book.catalog(store, "zhihu").get("image_limit")


def test_other_image_withdrawn_and_renewed_requires_a_fresh_selection(ready):
    store, _ = ready
    version, locked = exercise(store)
    second = image(store, "green")
    old = command(store, version, [locked, second])
    operations.revoke_asset(store, second)
    assert image(store, "green") == second
    fresh = command(store, version, [locked, second])
    with pytest.raises(DraftConflict, match="图片|授权"):
        service.mutate(store, dict(fresh, images=old["images"]))
    assert not store.objects("content")
    service.mutate(store, fresh)
    post, = store.objects("content")
    assert post["asset_ids"] == [locked, second]


def test_unlinked_exercise_needs_a_source_and_rechecks_the_entire_album_during_commit(ready, monkeypatch):
    store, _ = ready
    version = act(store, "paste", title="原创片段", body="喝水喝得真认真。", scene="日常记录")["selected"]
    first, last = approved_image(store), image(store, "purple")
    data = command(store, version, [first, last])
    with pytest.raises(ValueError, match="资料"):
        service.mutate(store, data)
    build = submission.build

    def late_change(*args):
        result = build(*args)
        operations.revoke_asset(store, last)
        return result

    monkeypatch.setattr(submission, "build", late_change)
    with pytest.raises(ValueError):
        service.mutate(store, dict(data, source="source"))
    assert not store.objects("content")
    assert "handoff" not in book.catalog(store, support.SITE)["sessions"][0]["versions"][0]

def test_text_revision_cannot_replace_a_confirmed_gallery_with_the_locked_photo(ready, monkeypatch):
    from plugins.operations import content_revision, content_writer

    store, _ = ready
    key, locked = exercise(store)
    album = [image(store, "orange"), locked, image(store, "green")]
    service.mutate(store, command(store, key, album))
    draft, = store.objects("content")
    version, policy = store.policy()
    monkeypatch.setattr(content_writer, "revise", lambda *args: dict(
        title="站得真整齐", body="喝水时，两只前爪并在一起。", source_ids=draft["source_ids"], asset_ids=[]))
    updated, error = content_revision.revise(store, policy, draft["day"], version, draft, store.objects("source"))
    assert not error and updated["asset_ids"] == album
    assert updated["require_operator_release"] and not store.objects("content_release")


def test_import_keeps_older_ordered_images_beyond_the_recent_window(ready):
    store, _ = ready
    first, last = approved_image(store), image(store, "purple")
    store.put("content", dict(title="以前的记录", body="本人观察的原文。", asset_ids=[first, last],
                             source_ids=["source"]), "earlier")
    for i in range(151):
        store.put("asset", {"authorized": True, "name": f"未使用的配图{i}"}, f"unrelated-{i}")
    work, = book.catalog(store, support.SITE)["works"]
    imported = act(store, "import", article=work["id"], content_revision=work["revision"])
    assert imported["sessions"][0]["assets"] == [first, last]
    assert {first, last} <= {row["id"] for row in imported["images"] if row.get("edition")}
    edited = act(store, "edit", version_id=imported["selected"], title="改过的标题", body="本人新核对的正文。")
    service.mutate(store, command(store, edited["selected"], [last, first]))
    by_title = {post["title"]: post["asset_ids"] for post in store.objects("content")}
    assert by_title == {"以前的记录": [first, last], "改过的标题": [last, first]}

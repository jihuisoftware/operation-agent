"""Local view choices must never become external actions or regenerate other parts of a post."""
from io import BytesIO

import pytest
from PIL import Image

from plugins.operations import content_library, content_release, content_versions, site_manuscript
from plugins.operations.store import encoded
from tests.plugins import test_operations_creative_release as support
from tests.plugins.test_operations_writing import request

manuscript = support.manuscript


def image(store, color):
    stream = BytesIO()
    Image.new("RGB", (32, 32), color).save(stream, "PNG")
    return store.add_asset(color + ".png", stream.getvalue(), True)


def patch(post, version, part, value=None, *, release=0, cancel=False, consent=None):
    edit = dict(part=part, confirmed_assets=consent or {})
    if value is not None:
        edit["value"] = value
    return request(version=version, content_revision=content_release.fingerprint(post), preview_edit=edit,
                   expected_release_revision=release, cancel_original_schedule=cancel)


def test_preview_changes_only_one_part_and_undo_invalidates_schedule(manuscript, monkeypatch):
    from plugins.operations import content_cover, model

    store, policy, version, post = manuscript
    key = post["id"]
    menu = content_library.detail(store, key)["creative_preview"]
    assert menu["work_name"] == post["title"] and menu["title_mode"] == "legacy"
    assert menu["allow_omission"] and not menu.get("undo")
    assert "work_name" not in content_release.manuscript(store, key)
    monkeypatch.setattr(content_cover, "with_candidate", lambda *a, **kw: pytest.fail("换标题不重做封面"))
    monkeypatch.setattr(model, "generate", lambda *a, **kw: pytest.fail("局部编辑不调用模型"))
    ordered = post["asset_ids"] + [image(store, "green"), image(store, "red")]
    content_versions.create(store, key, patch(post, version, "asset_ids", ordered))
    illustrated = content_release.manuscript(store, key)
    assert illustrated["asset_ids"] == ordered
    assert illustrated["body"] == post["body"] and illustrated["title"] == post["title"]
    release = support.review(store, illustrated, version)
    with pytest.raises(ValueError, match="排期"):
        content_versions.create(store, key, patch(illustrated, version, "title", "站得真整齐", release=release["revision"]))
    command = patch(illustrated, version, "title", "站得真整齐", release=release["revision"], cancel=True)
    saved = content_versions.create(store, key, command)
    assert saved == content_versions.create(store, key, command)
    current = content_release.manuscript(store, key)
    assert current["title"] == "站得真整齐" and current["work_name"] == post["title"]
    assert current["public_title_mode"] == "explicit" and current["require_operator_release"]
    assert current["body"] == post["body"] and current["asset_ids"] == ordered
    assert current["selected_topic"] == post["selected_topic"] and current["source_ids"] == post["source_ids"]
    assert current["quality"]["pass"] is None and not current.get("automatic_review")
    with store.connection() as db:
        cancelled = content_release.load(db, key)
        assert cancelled["state"] == "cancelled"
        public = site_manuscript.edition(store, db, key, version, policy)
        assert public["title"] == current["title"] and "work_name" not in public
    assert content_library.detail(store, key)["creative_preview"]["undo"] == "title"
    with pytest.raises(ValueError, match="已变化"):
        content_versions.create(store, key, patch(illustrated, version, "body", "手改配文"))
    content_versions.create(store, key, patch(current, version, "undo", release=cancelled["revision"]))
    restored = content_release.manuscript(store, key)
    assert restored["title"] == post["title"] and restored["asset_ids"] == ordered
    assert "public_title_mode" not in restored
    assert restored["edit_revision"] == 3 and restored["body"] == post["body"]
    assert len(store.objects("content_edit_history")) == 3
    assert not content_library.detail(store, key)["creative_preview"].get("undo")
    with store.connection() as db:
        assert content_release.load(db, key)["state"] == "cancelled"
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


@pytest.mark.parametrize("mode", ["omitted", "future"])
def test_unsupported_public_title_cannot_be_approved_or_distributed(manuscript, mode):
    store, policy, version, post = manuscript
    key = post["id"]
    proposed = dict(post, public_title_mode=mode, work_name="仅自己看的名字")
    assert content_release.fingerprint(post) != content_release.fingerprint(proposed)
    with pytest.raises(ValueError, match="标题"):
        content_release.review(store, key, dict(content_revision=content_release.fingerprint(post), version=version,
                               expected_revision=0, public_title_mode=mode))
    with store.connection() as db:
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(proposed), key))
    with pytest.raises(ValueError, match="标题"):
        support.review(store, proposed, version)
    with store.connection() as db, pytest.raises(ValueError, match="标题"):
        site_manuscript.edition(store, db, key, version, policy)
    from plugins.operations import publication_snapshot
    with store.connection() as db, pytest.raises(ValueError, match="标题"):
        publication_snapshot.capture(db, dict(kind="publish", content=proposed, account_id="me"), version, policy)
    assert not store.objects("content_release")


def test_caption_edit_and_undo_leave_the_public_title_and_photo_untouched(manuscript):
    store, _, version, post = manuscript
    key = post["id"]
    content_versions.create(store, key, patch(post, version, "body", "两只小爪子，整整齐齐。"))
    after = content_release.manuscript(store, key)
    assert after["body"] != post["body"] and after["title"] == post["title"]
    assert after["asset_ids"] == post["asset_ids"] and after["selected_topic"] == post["selected_topic"]
    content_versions.create(store, key, patch(after, version, "undo"))
    assert content_release.manuscript(store, key)["body"] == post["body"]


def test_preview_refuses_mixed_changes_invalid_titles_and_missing_locked_photo(manuscript):
    store, _, version, post = manuscript
    other = image(store, "blue")
    for command in (
        patch(post, version, "title", "  "),
        patch(post, version, "title", "字" * 21),
        patch(post, version, "title", "标题\n换行"),
        patch(post, version, "body", ""),
        patch(post, version, "asset_ids", [other]),
        patch(post, version, "asset_ids", post["asset_ids"] * 2),
        patch(post, version, "undo"),
        dict(patch(post, version, "title", "新题"), body="不应混入"),
    ):
        with pytest.raises(ValueError):
            content_versions.create(store, post["id"], command)
    assert not store.objects("content_edit_history") and not store.objects("content_release")

def test_real_preview_http_only_changes_the_public_title_and_protects_its_request(manuscript):
    from tests.plugins.test_operations_topic_training import client

    store, _, version, post = manuscript
    route = "/content/" + post["id"]
    with client(store) as call:
        options = call(route + "/details")["creative_preview"]
        assert options["work_name"] == post["title"]
        change = patch(post, version, "title", "今天喝水很认真")
        call(route + "/versions", dict(change, work_name="禁止使用这个标题"), 400)
        result = call(route + "/versions", change)
        assert call(route + "/versions", change) == result
        call(route + "/versions", patch(post, version, "title", "过期标题"), 400)
        updated = call(route + "/details")
        assert updated["creative_preview"]["undo_value"] == post["title"]
        assert updated["creative_preview"]["title_mode"] == "explicit"
        summary, = call("/library/content?filter=drafts&compact=true")["content"]
        assert summary["work_name"] == post["title"] and summary["title"] == "今天喝水很认真"
    assert not store.objects("content_release") and not store.objects("publication_snapshot")


def test_undo_of_removed_image_does_not_reuse_replaced_consent(manuscript):
    from plugins.operations import service

    store, _, version, post = manuscript
    key = post["id"]
    extra = image(store, "blue")
    content_versions.create(store, key, patch(post, version, "asset_ids", [*post["asset_ids"], extra]))
    first = content_release.manuscript(store, key)
    content_versions.create(store, key, patch(first, version, "asset_ids", post["asset_ids"]))
    second = content_release.manuscript(store, key)
    service.revoke_asset(store, extra)
    assert image(store, "blue") == extra
    version = store.policy()[0]
    with pytest.raises(ValueError, match="授权"):
        content_versions.create(store, key, patch(second, version, "undo"))
    assert content_release.manuscript(store, key)["asset_ids"] == post["asset_ids"]
    assert not store.objects("content_release")

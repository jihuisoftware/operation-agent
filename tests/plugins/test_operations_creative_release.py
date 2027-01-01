"""A creative brief must still protect the final edited text at every review boundary."""
import pytest

from plugins.operations import content_library, content_release, content_versions, login_status, model, site_manuscript
from plugins.operations import writing_drafts, writing_submission
from plugins.operations.training import service
from plugins.operations.writing_document import from_plain
from tests.plugins.operations_support import approved_image
from tests.plugins.test_operations_creative_brief import example
from tests.plugins.test_operations_creative_training import PEER, launch, lock, workspace
from tests.plugins.test_operations_topic_training import start
from tests.plugins.test_operations_training import act
from tests.plugins.test_operations_writing import request


@pytest.fixture
def manuscript(tmp_path, monkeypatch):
    def setup(path, patch):
        store, policy, day = workspace(path, patch)
        store.claim("web", busy=True)
        login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
        return store, policy, day

    store, policy, _, version = example(tmp_path, monkeypatch, factory=setup)
    image = approved_image(store)
    lock(store, image)
    answer = dict(versions=[dict(title="喝水也认真", body="两只小爪子排得好整齐。")])
    monkeypatch.setattr(model, "generate", lambda *args, **kwargs: answer)
    trial = service.mutate(store, start(launch(store)))
    act(store, "submit", version_id=trial["selected"], cover=image, confirmed=True)
    post, = store.objects("content")
    return store, policy, version, post


def edit(store, key, body):
    data = writing_drafts.detail(store, key)
    fields = dict(writing_drafts.fields(data), document=from_plain(body, [data["cover_asset_id"]]))
    return writing_drafts.save(store, key, request(**fields, expected_revision=data["revision"]))


def review(store, post, version):
    return content_release.review(store, post["id"], dict(version=version, expected_revision=0,
                                  content_revision=content_release.fingerprint(post)))


@pytest.mark.parametrize("body, reason", [("我家每天都这样喝水。", "频次"), (PEER, "主参考")])
def test_editor_flags_unverified_copy_and_only_submits_the_corrected_revision(manuscript, body, reason):
    store, _, version, post = manuscript
    key = writing_drafts.create(store, request(from_content=post["id"]))["id"]
    edit(store, key, body)
    page = writing_drafts.detail(store, key)
    assert not page["preview"]["can_submit"] and reason in str(page["preview"]["issues"])
    with pytest.raises(ValueError, match=reason):
        writing_submission.submit(store, key, request(version=version, expected_revision=2))
    assert content_release.manuscript(store, post["id"])["body"] == post["body"]
    assert not store.objects("content_edit_history")
    edit(store, key, "前爪并拢，喝水。")
    command = request(version=version, expected_revision=3)
    receipt = writing_submission.submit(store, key, command)
    assert writing_submission.submit(store, key, command) == receipt
    current = content_release.manuscript(store, receipt["content_id"])
    assert current["selected_topic"] == post["selected_topic"]
    assert current["require_operator_release"] and len(store.objects("content_edit_history")) == 1
    assert not store.objects("content_release")
    assert review(store, current, version)["reviewer"] == "human"


def test_old_hand_edit_cannot_be_scheduled_or_distributed_until_corrected(manuscript):
    store, policy, version, post = manuscript
    content_versions.create(store, post["id"], request(version=version, body="它喝了整整30分钟。",
                            content_revision=content_release.fingerprint(post)))
    edited = content_release.manuscript(store, post["id"])
    assert not edited["ready"] and edited["state"] == "needs_material"
    assert "30分钟" in content_library.detail(store, post["id"])["content"]["material_problem"]
    with store.connection() as db, pytest.raises(ValueError, match="数值"):
        site_manuscript.edition(store, db, post["id"], version, policy)
    with pytest.raises(ValueError, match="数值"):
        review(store, edited, version)
    assert not store.objects("content_release")
    content_versions.create(store, post["id"], request(version=version, body="喝水也要并拢前爪。",
                            content_revision=content_release.fingerprint(edited)))
    corrected = content_release.manuscript(store, post["id"])
    assert "material_problem" not in content_library.detail(store, post["id"])["content"]
    with store.connection() as db:
        assert site_manuscript.edition(store, db, post["id"], version, policy)["body"] == corrected["body"]
    assert review(store, corrected, version)["reviewer"] == "human"
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()

def test_authorization_replaced_after_preview_cannot_overwrite_the_reviewed_version(manuscript, monkeypatch):
    from plugins.operations import service as operations

    store, _, version, post = manuscript
    key = writing_drafts.create(store, request(from_content=post["id"]))["id"]
    edit(store, key, "喝水时，前爪贴得真整齐。")
    assert writing_drafts.detail(store, key)["preview"]["can_submit"]
    build = writing_submission.build

    def reauthorize(*args, **kwargs):
        value = build(*args, **kwargs)
        operations.revoke_asset(store, post["asset_ids"][0])
        assert approved_image(store) == post["asset_ids"][0]
        return value

    monkeypatch.setattr(writing_submission, "build", reauthorize)
    with pytest.raises(ValueError, match="规则已变化|授权"):
        writing_submission.submit(store, key, request(version=version, expected_revision=2))
    assert not store.objects("content_edit_history") and not store.objects("content_release")
    assert not writing_drafts.detail(store, key)["preview"]["can_submit"]
    with pytest.raises(ValueError, match="授权"):
        review(store, post, store.policy()[0])


def test_removing_a_peer_does_not_expose_deleted_text_or_drop_observation_constraints(manuscript):
    from plugins.operations.recycle import change
    from tests.plugins.test_operations_recycle_materials import remove

    store, _, version, post = manuscript
    receipt = remove(store, "source", post["source_ids"])
    change(store.workspace, {"action": "purge", "id": receipt, "confirmed": True})
    key = writing_drafts.create(store, request(from_content=post["id"]))["id"]
    copy = writing_drafts.create(store, request(copy_from=key))["id"]
    edit(store, copy, "它每天都喝得这么认真。")
    preview = writing_drafts.detail(store, copy)["preview"]
    assert "频次" in str(preview["issues"]) and PEER not in str(preview)
    with pytest.raises(ValueError, match="频次"):
        writing_submission.submit(store, copy, request(version=version, expected_revision=2))
    assert len(store.objects("content")) == 1 and not store.objects("content_release")
    assert writing_drafts.detail(store, key)["preview"]["can_submit"]
    assert review(store, post, version)["source_signatures"] == post["selected_topic"]["creative_brief"]["evidence_versions"]

def test_confirming_repaired_peer_text_cannot_clear_an_unresolved_claim(manuscript):
    from plugins.operations import source_refresh
    from tests.plugins.test_operations_source_refresh import repair

    store, _, version, post = manuscript
    content_versions.create(store, post["id"], request(version=version, body="每天喝水30分钟。",
                            content_revision=content_release.fingerprint(post)))
    repair(store, "每天喝水30分钟。" + PEER * 25)
    edited = content_release.manuscript(store, post["id"])
    command = dict(action="preview", version=version, expected_release_revision=0,
                   content_revision=content_release.fingerprint(edited))
    preview = source_refresh.handle(store, post["id"], command)
    apply = dict(command, action="apply", confirmed=["source"], **{
        name: preview[name] for name in ("review", "request_id", "issued")
    })
    saved = source_refresh.handle(store, post["id"], apply)
    assert source_refresh.handle(store, post["id"], apply) == saved
    updated = content_release.manuscript(store, post["id"])
    assert updated["selected_topic"] == post["selected_topic"]
    assert updated["state"] == "needs_material" and "频次" in updated["quality"]["reason"]
    with pytest.raises(ValueError, match="频次"):
        review(store, updated, version)
    assert not store.objects("content_release")

def test_switching_the_writing_account_cannot_overwrite_a_card_as_an_unfinished_edit(manuscript):
    store, _, _, post = manuscript
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="other"))
    version, _ = store.policy()
    with pytest.raises(ValueError, match="账号"):
        content_versions.create(store, post["id"], request(version=version, body="改成另一句话。",
                                content_revision=content_release.fingerprint(post)))
    assert not store.objects("content_edit_history")
    assert content_release.manuscript(store, post["id"])["body"] == post["body"]

"""A private exercise must not lose the creative brief at a workflow boundary."""
import pytest

from plugins.operations import model, service as operations, topics
from plugins.operations.policy import local_day
from plugins.operations.training import book, proposals, service
from plugins.operations.workspaces import Workspaces
from tests.plugins.operations_support import approved_image, prepare_materials
from tests.plugins.test_operations_creative_brief import example
from tests.plugins.test_operations_topic_training import client, request, start
from tests.plugins.test_operations_training import act

PEER = "仅作灵感的同行案例，不能作为本人的经历。"
OBSERVED = "今天喝水时两只前爪并拢。"
SITE = "xiaohongshu"


def workspace(path, patch):
    (path / "config.yaml").write_text("{}")
    patch.setenv("HERMES_HOME", str(path))
    return seed(Workspaces().store(), patch)


def seed(store, patch):
    version, policy = store.policy()
    policy.update(topic="宠物生活", goal="真实记录", enabled=True)
    policy["modules"].update(content=True, organize=True, research=True, topics=True)
    store.configure(policy, version)
    day = local_day(policy)
    store.put("source", dict(day=day, scope_topic=policy["topic"], text=PEER * 20, state="read",
                             title="厨房喝水站姿", url="https://peer.example/post/1"), "source")
    prepare_materials(store, policy, day, patch)
    return store, policy, day


@pytest.fixture
def ready(tmp_path, monkeypatch):
    store, _, _, _ = example(tmp_path, monkeypatch, factory=workspace)
    calls = []

    def generate(owner, policy, day, instruction, data, **kw):
        calls.append(data)
        return dict(versions=[dict(title="喝水也认真", body="两只小爪子排得好整齐。")])

    monkeypatch.setattr(model, "generate", generate)
    return store, calls


def lock(store, image, title="小手放得挺规矩"):
    catalog = topics.catalog(store)
    return topics.select(store, dict(version=catalog["version"], brief_id=catalog["brief_id"], candidate_index=0,
                        creative_stamp=catalog["creative_stamp"],
                        creative=dict(observation=OBSERVED, title=title, asset_id=image, confirmed=True, limit=45)))


def launch(store):
    selected = proposals.catalog(store)["selected"]
    ref = selected["trial"]
    preview = proposals.preview(store, ref)
    return book.catalog(store, SITE, selection=request(ref, preview["items"])["selection"], proposal=ref)


def test_missing_photo_never_reaches_a_training_request_or_the_ordinary_dropdown(ready):
    store, calls = ready
    with client(store) as call:
        candidate, = call()["candidates"]
        assert candidate["creative_brief"]["missing"] and "trial" not in candidate
        assert not call("/writing-training")["topics"]
        call("/topics/training", dict(brief_id=call()["brief_id"], candidate_index=0, review="old"), 409)
    assert not calls and not store.objects("writing_training")


def test_locked_evidence_follows_rewrite_and_submission_without_using_peer_text(ready):
    store, calls = ready
    image = approved_image(store)
    chosen = lock(store, image)
    with client(store) as call:
        ref = call()["selected"]["trial"]
        preview = call("/topics/training", ref)
        assert preview["title"] == chosen["title"] and PEER not in str(preview)
        assert preview["items"][0]["role"] == "inspiration"
        assert preview["card"]["form"] == "实拍配文" and "画面" in preview["card"]["division"]
        stripped = request(ref, preview["items"])
        stripped.pop("proposal")
        call("/writing-training/selection", stripped, 409)
        call("/writing-training/selection", request(ref, preview["items"], "zhihu"), 409)
        data = call("/writing-training/selection", request(ref, preview["items"]))
        assert PEER not in str(data["selection"])
        command = start(data)
        call("/writing-training", dict(command, sources=["other"]), 409)
        result = call("/writing-training", command)
        assert call("/writing-training", command)["selected"] == result["selected"]
    first = result["selected"]
    rewritten = act(store, "generate", mode="同题重写", version_id=first)
    assert len(calls) == 2 and PEER not in str(calls)
    for context in calls:
        assert context["本篇创作卡"]["form"] == "实拍配文"
        assert not context["资料"] and OBSERVED in str(context)
        assert chosen["creative_brief"]["technique"] in str(context)
        assert chosen["creative_brief"]["scope"] not in str(context)
    version = rewritten["selected"]
    act(store, "submit", version_id=version, cover=image, confirmed=True)
    act(store, "submit", version_id=version, cover=image, confirmed=True)
    post, = store.objects("content")
    assert post["selected_topic"]["creative_brief"] == chosen["creative_brief"]
    assert post["selected_topic"]["title"] == chosen["title"]
    assert post["asset_ids"] == [image] and post["require_operator_release"] and post["state"] == "pending_review"
    assert not store.objects("content_release")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()


def test_new_lock_invalidates_old_reference_and_revoked_photo_blocks_even_after_renewal(ready):
    store, calls = ready
    image = approved_image(store)
    lock(store, image)
    old = start(launch(store))
    lock(store, image, "前爪并拢")
    with pytest.raises(ValueError):
        service.mutate(store, old)
    assert not calls
    result = service.mutate(store, start(launch(store)))
    operations.revoke_asset(store, image)
    assert approved_image(store) == image
    with pytest.raises(ValueError):
        act(store, "submit", version_id=result["selected"], cover=image, confirmed=True)
    with pytest.raises(ValueError):
        act(store, "generate", mode="同题重写", version_id=result["selected"])
    assert len(calls) == 1 and not store.objects("content")


def test_hand_edits_cannot_invent_personal_claims_or_remove_the_bound_image(ready):
    store, _ = ready
    image = approved_image(store)
    lock(store, image)
    result = service.mutate(store, start(launch(store)))
    with pytest.raises(ValueError):
        act(store, "submit", version_id=result["selected"], cover="another", confirmed=True)
    altered = act(store, "edit", version_id=result["selected"], title="喝水", body="我家每天喝水五次。")
    with pytest.raises(ValueError, match="频次|数值"):
        act(store, "submit", version_id=altered["selected"], cover=image, confirmed=True)
    assert not store.objects("content")

def test_recalled_photo_cannot_supply_a_training_example_to_a_new_manuscript(ready):
    from plugins.operations import writing_preferences

    store, _ = ready
    image = approved_image(store)
    lock(store, image)
    result = service.mutate(store, start(launch(store)))
    act(store, "reference", version_id=result["selected"])
    policy = store.policy()[1]
    assert "两只小爪子" in str(writing_preferences.snapshot(store, policy).get("examples"))
    operations.revoke_asset(store, image)
    assert approved_image(store) == image
    assert "两只小爪子" not in str(writing_preferences.snapshot(store, policy).get("examples"))


def test_reimport_keeps_the_original_card_and_rechecks_consent_during_rewrite(ready, monkeypatch):
    store, _ = ready
    image = approved_image(store)
    lock(store, image)
    trial = service.mutate(store, start(launch(store)))
    result = act(store, "submit", version_id=trial["selected"], cover=image, confirmed=True)
    work, = result["works"]
    original = act(store, "import", article=work["id"], content_revision=work["revision"])
    key = original["selected"]
    assert all(item["card"]["observation"] == OBSERVED for item in original["sessions"])

    def lose_consent(owner, policy, day, instruction, data, **options):
        assert PEER not in str(data) and OBSERVED in str(data)
        operations.revoke_asset(owner, image)
        return dict(versions=[dict(title="喝水也认真", body="不应留下的版本。")])

    monkeypatch.setattr(model, "generate", lose_consent)
    with pytest.raises(ValueError):
        act(store, "generate", mode="同题重写", version_id=key)
    assert "不应留下的版本" not in str(book.catalog(store, SITE)["sessions"])

def test_example_card_rechecks_the_exact_scene_and_withdrawn_example_before_rewriting(tmp_path, monkeypatch):
    from tests.plugins.test_operations_creative_brief import configure

    store, policy, day = workspace(tmp_path, monkeypatch)
    configure(store, "example")
    page = act(store, "library_add", entries=[
        dict(scene="趣事分享", title="小日常", body="半夜搬走了自己的小窝。"),
        dict(scene="知识科普", title="无关示例", body="不应带到轻松分享。"),
    ])
    example_id = next(item["id"] for item in page["library"] if item["title"] == "小日常")
    candidate = dict(title="喝水的样子", scene="趣事分享", need="无需补充", source_ids=["source"],
                     sharing=dict(decision="可写", detail="喝水也像站军姿", reason="日常动作有反差"))
    monkeypatch.setattr(topics, "generate", lambda *args, **kw: dict(topics=[candidate]))
    topics.generate_topics(store, policy, day, store.policy()[0])
    ref = proposals.catalog(store)["candidates"][0]["trial"]
    preview = proposals.preview(store, ref)
    exercise = book.catalog(store, SITE, selection=request(ref, preview["items"])["selection"], proposal=ref)
    calls = []

    def generate(owner, policy, day, instruction, data, **kw):
        calls.append(data)
        return dict(versions=[dict(title="喝水", body="认真起来很可爱。")])

    monkeypatch.setattr(model, "generate", generate)
    result = service.mutate(store, start(exercise))
    assert "半夜搬走" in str(calls) and "无关示例" not in str(calls)
    assert calls[0]["资料"] and preview["items"][0]["role"] == "fact"
    act(store, "library_toggle", example_id=example_id)
    with pytest.raises(ValueError, match="范文|创作"):
        act(store, "generate", mode="同题重写", version_id=result["selected"])
    assert len(calls) == 1

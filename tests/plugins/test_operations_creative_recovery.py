"""A writing checkpoint is useful only for the same authorized creative task."""
import pytest

from plugins.operations import content, content_release, content_versions, content_writer, topics
from plugins.operations.outcomes import StageSkipped
from tests.plugins.operations_support import approved_image, editorial_outline
from tests.plugins.test_operations_content_autorepair import configured
from tests.plugins import test_operations_content_review as support
from tests.plugins.test_operations_content_writer import draft
from tests.plugins.test_operations_creative_brief import configure
from tests.plugins.test_operations_creative_evidence import accepted
from tests.plugins.test_operations_training import act
from tests.plugins.test_operations_writing import request

review_manuscript = support.manuscript


def choose(store, title, image, observation="亲自对照了工程记录中的两处说明。"):
    menu = topics.catalog(store)
    return topics.select(store, dict(version=menu["version"], brief_id=menu["brief_id"], candidate_index=0,
                         creative_stamp=menu["creative_stamp"], creative=dict(title=title, asset_id=image,
                         observation=observation, confirmed=True)))


@pytest.fixture
def project(tmp_path, monkeypatch):
    store, policy, day = configured(tmp_path, monkeypatch)
    policy["modules"]["topics"] = True
    version = store.configure(policy, 1)
    policy = store.policy()[1]
    configure(store, "example")
    library = act(store, "library_add", entries=[
        dict(scene="经验分享", title="对照记录", body="读完手册后，我把两段相近的说明列在一起。")
    ])
    proposal = dict(title="两段说明的区别", scene="经验分享", focus="如何分别核对", need="记录",
                    source_ids=["source"], reason="同名概念易混淆")
    monkeypatch.setattr(topics, "generate", lambda *args, **kwargs: dict(topics=[proposal]))
    topics.generate_topics(store, policy, day, version)
    image = approved_image(store)
    selected = choose(store, "原题", image)
    assert selected["creative_brief"]["route"] == "professional"
    return (store, policy, day, version), image, library["library"][0]["id"]


@pytest.mark.parametrize("stop", ["outline", "retry", "shorten"])
def test_changing_selection_or_withdrawing_example_stops_before_next_request(project, monkeypatch, stop):
    args, image, sample = project
    store = args[0]
    stages = []

    def generate(owner, policy, day, instruction, data, **kwargs):
        stage = data["writing_stage"]
        stages.append(stage)
        if stage == "writing_outline":
            if stop == "outline":
                choose(store, "换一个题目", image)
            if stop == "retry" and len(stages) == 1:
                act(store, "library_toggle", example_id=sample)
                return {}
            return editorial_outline(data)
        if stage == "writing_draft" and stop == "shorten":
            act(store, "library_toggle", example_id=sample)
            return draft("原稿过长。" * 220)
        return draft()

    monkeypatch.setattr(content_writer, "generate", generate)
    with pytest.raises(StageSkipped):
        content.produce_content(*args)
    assert stages == (["writing_outline", "writing_draft"] if stop == "shorten" else ["writing_outline"])
    assert len(store.objects("writing_outline")) == (1 if stop == "shorten" else 0)
    assert not store.objects("content")


def test_unchanged_long_form_resumes_once_and_keeps_the_brief_through_a_revision(project, monkeypatch):
    args, image, _ = project
    store = args[0]
    calls = []

    def generate(owner, policy, day, instruction, data, **kwargs):
        stage = data.get("writing_stage", "review")
        calls.append(stage)
        if stage == "writing_outline":
            return editorial_outline(data)
        if stage == "writing_draft":
            if calls.count(stage) == 1:
                raise TimeoutError("中断")
            assert "对照记录" in str(data["writing_skill"]["examples"])
            return draft("完全一样。")
        if stage == "writing_revision":
            assert data["selected_topic"]["title"] == "原题"
            return draft("对照记录后，发现两处说明需要分别核对。")
        check = accepted()
        if data["content"]["body"] == "完全一样。":
            check["creative_check"].update(focus_ok=False, reason="没有说明如何核对")
        return check

    monkeypatch.setattr(content_writer, "generate", generate)
    monkeypatch.setattr(content, "generate", generate)
    with pytest.raises(TimeoutError):
        content.produce_content(*args)
    assert len(store.objects("writing_outline")) == 1 and not store.objects("content")
    result = content.produce_content(*args)
    assert result["writing_state"] == "resumed_outline" and result["ready"]
    assert content.produce_content(*args)["writing_state"] == "reused"
    assert calls == ["writing_outline", "writing_draft", "writing_draft", "review", "writing_revision", "review"]
    article, = store.objects("content")
    assert article["asset_ids"] == [image] and article["require_operator_release"]
    assert article["selected_topic"]["title"] == "原题" and "分别核对" in article["body"]
    assert not store.objects("content_release")


def test_manual_edit_during_review_stops_format_retry_and_preserves_the_edit(project, monkeypatch):
    args, _, _ = project
    store, _, _, version = args
    calls = []

    def generate(owner, policy, day, instruction, data, **kwargs):
        if data.get("writing_stage") == "writing_outline":
            return editorial_outline(data)
        if data.get("writing_stage") == "writing_draft":
            return draft()
        calls.append(data["content"]["body"])
        if len(calls) == 1:
            post, = store.objects("content")
            content_versions.create(store, post["id"], request(body="本人已经改了正文。", version=version,
                                    content_revision=content_release.fingerprint(post)))
            return {}
        return accepted()

    monkeypatch.setattr(content_writer, "generate", generate)
    monkeypatch.setattr(content, "generate", generate)
    with pytest.raises((ValueError, StageSkipped), match="稿件已变化"):
        content.produce_content(*args)
    assert calls == [draft()["body"]]
    post, = store.objects("content")
    assert post["body"] == "本人已经改了正文。" and not store.objects("content_release")

@pytest.mark.parametrize("edit_before_cover", [False, True])
def test_idle_repair_rechecks_the_saved_parent_before_retry_or_cover(tmp_path, monkeypatch, edit_before_cover):
    from plugins.operations import content_repair, content_revision

    store, policy, day = configured(tmp_path, monkeypatch)
    original = dict(draft("无法核实的旧说法。"), id="original", day=day, version=1, designer_required=True,
                    ready=False, quality={"pass": False, "preflight": True, "reason": "去掉无依据的说法"})
    store.put("content", original, original["id"])
    calls = []
    replacement = dict(draft("分别核对两个概念。"), title="如何核对概念")
    monkeypatch.setattr(content_writer, "revise", lambda *args: replacement)

    def check(owner, rules, date, instruction, data):
        assert data["content"]["body"] == replacement["body"]
        calls.append("检查")
        if edit_before_cover:
            content_versions.create(store, original["id"], request(version=1, body="本人修改的稿件。",
                                    content_revision=content_release.fingerprint(original)))
        elif len(calls) == 1:
            return {"pass": "格式错误"}
        return {"pass": True, "reason": "已改正"}

    def cover(owner, parent, value, version, feedback):
        calls.append("封面")
        assert parent["body"] == original["body"] and value["body"] == replacement["body"]
        return dict(value, asset_ids=[approved_image(store)])

    monkeypatch.setattr(content, "generate", check)
    monkeypatch.setattr(content_repair, "redesign", cover)
    args = store, policy, day, 1, original, store.objects("source")
    if edit_before_cover:
        with pytest.raises(ValueError, match="稿件已变化"):
            content_revision.revise(*args, repair=True)
        assert calls == ["检查"]
        assert content_release.manuscript(store, original["id"])["body"] == "本人修改的稿件。"
    else:
        saved, error = content_revision.revise(*args, repair=True)
        assert not error and saved["body"] == replacement["body"]
        assert calls == ["检查", "检查", "封面"]
    assert not store.objects("content_release")
    attempt, = store.objects("content_revision_attempt")
    assert attempt["state"] == ("failed" if edit_before_cover else "completed")

def test_late_review_and_revision_reservation_cannot_change_a_newly_approved_draft(review_manuscript):
    from plugins.operations import content_recovery, content_revision

    store, _, _, post = review_manuscript
    support.approve(store, post)
    with store.connection() as db:
        release = content_release.load(db, post["id"])
    assert release["reviewer"] == "human"
    with pytest.raises(StageSkipped, match="已审核"):
        content_recovery.save_review(store, 1, post, {"pass": False, "reason": "迟到的审核结果"})
    with pytest.raises(StageSkipped, match="已审核"):
        content_revision.reserve(store, post, 1)
    assert content_release.manuscript(store, post["id"])["quality"] == post["quality"]
    assert not store.objects("content_revision_attempt")
    with store.connection() as db:
        assert content_release.load(db, post["id"]) == release

def test_first_configuration_keeps_the_same_business_input_after_reopening(tmp_path, monkeypatch):
    from plugins.operations.operator_research import memory_input
    from plugins.operations.policy import local_day
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    directory = Workspaces(tmp_path)
    store = directory.store()
    owner, key = store.scope["business_id"], store.scope["id"]
    version, policy = store.policy()
    store.configure(dict(policy, topic="第一份主题计划"), version)
    directory.rename("businesses", owner, "本地测试业务")
    day = local_day(policy)
    initial = memory_input(store, day, "如何核对", {})["business_context"]
    reopened = memory_input(directory.store(owner, key), day, "如何核对", {})["business_context"]
    assert initial == reopened
    assert initial["name"] == "本地测试业务" and initial["topic"] == "第一份主题计划"
    assert (initial["business_id"], initial["topic_id"]) == (owner, key)

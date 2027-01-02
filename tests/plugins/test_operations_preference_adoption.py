"""Only adopted fields remain bound to the scene and the evidence behind a proposal."""
import pytest

from plugins.operations import writing_learning, writing_preferences as prefs
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_writing_edits as ordinary

desk = ordinary.desk
SITE = ordinary.SITE
NEXT = "日常记录"


def request(page, **changes):
    return dict(platform=SITE, stamp=page["stamp"], outcome_stamp=page.get("outcomes", {}).get("stamp"),
                values={**page["values"], **changes})


def drafts(desk):
    page = ordinary.catalog(desk)
    prefs.update(desk, dict(request(page, scene=ordinary.SCENE), action="save"))
    ordinary.article(desk, "采访", scene=ordinary.SCENE)
    return ordinary.article(desk, "散步", scene=NEXT)


def suggest(desk, monkeypatch, page, scene):
    calls = []

    def recommend(_store, _policy, _day, _instruction, data, **_):
        calls.append(data)
        return dict(values=dict(page["values"], length="详细展开", voice="专业务实"), reason="按场景核对")

    monkeypatch.setattr(writing_learning.model, "generate", recommend)
    result = writing_learning.generate(desk, dict(request(page, scene=scene), mode="suggest"))
    return result, calls


def test_pending_scene_drives_recommendation_and_changed_drafts_block_preview_and_save(desk, monkeypatch):
    key = drafts(desk)
    page = ordinary.catalog(desk)
    result, calls = suggest(desk, monkeypatch, page, NEXT)
    assert [item["scene"] for item in calls[0]["改稿统计"]] == [NEXT]
    assert result["values"]["scene"] == NEXT
    assert result["basis"]["改稿统计"] == 1
    assert all(title not in str(result) for title in ("散步", "采访"))
    mixed = dict(request(page, scene=NEXT, length="详细展开", notes="手动补充"), recommended=True,
                 recommended_fields=["length"], recommendation_stamp=result["recommendation_stamp"])
    ordinary.edit(desk, key, ordinary.ORIGINAL)
    assert ordinary.catalog(desk)["outcomes"] == page["outcomes"]
    for mode in ("preview", "suggest"):
        with pytest.raises(DraftConflict, match="依据"):
            writing_learning.generate(desk, dict(mixed, mode=mode))
    assert len(calls) == 1
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, dict(mixed, action="save"))
    assert ordinary.catalog(desk)["values"] == page["values"]
    manual = prefs.update(desk, dict(request(page, notes="手动补充"), action="save", recommended=False))
    assert manual["values"]["notes"] == "手动补充" and manual["values"]["scene"] == ordinary.SCENE
    assert manual["current_reason"] == "手动保存"


def test_changed_target_scene_during_generation_does_not_return_an_outdated_proposal(desk, monkeypatch):
    key = drafts(desk)
    page = ordinary.catalog(desk)

    def change(_store, _policy, _day, _instruction, _data, **_):
        ordinary.edit(desk, key, ordinary.ORIGINAL)
        return dict(values=page["values"], reason="过期建议")

    monkeypatch.setattr(writing_learning.model, "generate", change)
    with pytest.raises(DraftConflict, match="依据"):
        writing_learning.generate(desk, dict(request(page, scene=NEXT), mode="suggest"))


def test_recommended_save_cannot_drop_its_stamp_after_a_withdrawal(desk):
    ordinary.article(desk, "草稿")
    page = ordinary.catalog(desk)
    row, = page["outcomes"]["items"]
    ordinary.toggle(desk, page, row, False)
    partial = dict(request(page, length="详细展开", visual="图解步骤"), action="save", recommended=True)
    del partial["outcome_stamp"]
    with pytest.raises(DraftConflict, match="依据"):
        prefs.update(desk, partial)
    assert ordinary.catalog(desk)["values"] == page["values"]


def test_selective_history_keeps_only_adopted_labels_and_rejects_unknown_fields(desk, monkeypatch):
    page = ordinary.catalog(desk)
    result, _ = suggest(desk, monkeypatch, page, NEXT)
    mixed = dict(request(page, scene=NEXT, length="详细展开", notes="自己补的"), action="save", recommended=True,
                 recommendation_stamp=result["recommendation_stamp"], recommended_fields=["length"])
    for invalid in ([], "length", ["title"], ["scene"], ["length", "length"], [False], ["headline"]):
        with pytest.raises(ValueError):
            prefs.update(desk, dict(mixed, recommended_fields=invalid))
    with pytest.raises(DraftConflict):
        prefs.update(desk, dict(mixed, values=dict(mixed["values"], scene=ordinary.SCENE)))
    saved = prefs.update(desk, mixed)
    assert saved["values"] == mixed["values"]
    assert saved["current_reason"] == "采纳 AI 推荐 · 篇幅"
    restored = prefs.update(desk, dict(request(saved), action="restore", revision=0))
    assert restored["history"][0]["reason"] == "采纳 AI 推荐 · 篇幅"
    assert restored["values"] == page["values"]
    assert not desk.objects("content_release")


def test_scene_switch_filters_both_ratings_and_writing_feedback_before_recommending(desk, monkeypatch):
    drafts(desk)
    page = ordinary.catalog(desk)
    for row in page["articles"]:
        edit = dict(platform=SITE, article=row["id"], text_key=row["text_key"], content_revision=row["revision"])
        page = prefs.update(desk, dict(edit, stamp=page["stamp"], action="feedback", rating="like"))
        page = prefs.update(desk, dict(edit, stamp=page["stamp"], action="score", score=4))
    _, calls = suggest(desk, monkeypatch, page, NEXT)
    for name in ("写法反馈", "文章评分"):
        assert [item["场景"] for item in calls[0][name]] == [NEXT]
    assert ordinary.catalog(desk)["values"]["scene"] == ordinary.SCENE


def test_withdrawing_the_used_edit_during_preview_discards_the_reply(desk, monkeypatch):
    key = drafts(desk)
    page = ordinary.catalog(desk)
    result, _ = suggest(desk, monkeypatch, page, NEXT)
    command = dict(request(page, scene=NEXT, length="详细展开"), mode="preview", recommended=True,
                   recommendation_stamp=result["recommendation_stamp"])

    def change(_store, _policy, _day, _instruction, _data, **_):
        ordinary.edit(desk, key, ordinary.ORIGINAL)
        return dict(title="现场笔记", body="手写记录。")

    monkeypatch.setattr(writing_learning.model, "generate", change)
    with pytest.raises(DraftConflict, match="依据"):
        writing_learning.generate(desk, command)
    assert ordinary.catalog(desk)["values"] == page["values"]

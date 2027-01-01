"""Repeated copies of supplied writing are not independent training votes."""
import pytest

from plugins.operations import writing_preferences as prefs
from plugins.operations.training import application, book, coach, memory
from tests.plugins.test_operations_portable_assets import workspace
from tests.plugins.test_operations_training_evidence import SCENE, SITE, act, inputs, trial
from tests.plugins.test_operations_writing_references import mark

TEXT = "咖啡馆的 Café 招牌只亮了一半。"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return workspace(tmp_path / "writing", monkeypatch).store()


def paste(store, title, text=TEXT):
    return act(store, "paste", scene=SCENE, title=title, body=text)["selected"]


def review(store, key, monkeypatch, signal="精简"):
    with monkeypatch.context() as local:
        local.setattr(coach, "run", lambda *_: dict(summary="合成练习", signals=[signal]))
        return act(store, "learn", version_id=key, score=4, note=signal, range="当前场景")


def plan(store):
    _, policy = store.policy()
    with store.connection() as db:
        current = prefs.read(store, db, policy, SITE)
        return application.prepare(db, current, policy, SITE).get(SCENE, {})


def test_retitling_and_whitespace_do_not_turn_one_training_article_into_a_stable_rule(desk, monkeypatch):
    keys = []
    for index, text in enumerate([TEXT, TEXT.replace("é", "e\u0301"), TEXT.replace(" ", "\n")]):
        key = paste(desk, f"第{index}次", text)
        keys.append(key)
        page = review(desk, key, monkeypatch)
    rule, = page["rules"]
    assert (rule["state"], rule["count"], rule["total"]) == ("候选", 1, 1)
    assert rule["sources"] == keys[-1:] and set(rule["earlier"]) == set(keys[:-1])
    assert not trial(desk)
    lesson = plan(desk)
    assert lesson["training_candidates"][0]["支持篇数"] == 1
    assert len(lesson["training_feedback"]) == 1
    restored = act(desk, "withdraw", version_id=keys[-1])
    assert restored["rules"][0]["sources"] == [keys[1]]
    assert len(restored["sessions"]) == 3 and restored["stats"]["count"] == 2


def test_work_library_and_paste_share_one_vote_until_real_independent_articles_arrive(desk, monkeypatch):
    key = desk.put("content", dict(title="现场观察", body=TEXT, platform=SITE, writing_skill={"scene": SCENE}))
    whence, = book.catalog(desk, SITE)["works"]
    first = act(desk, "import", article=key, content_revision=whence["revision"])["selected"]
    review(desk, first, monkeypatch)
    page = act(desk, "library_add", entries=[dict(title="手记", body=TEXT, scene=SCENE)])
    copy = act(desk, "library_train", example_id=page["library"][0]["id"])["selected"]
    review(desk, copy, monkeypatch)
    latest = paste(desk, "新标题")
    page = review(desk, latest, monkeypatch, "展开")
    rule, = page["rules"]
    assert rule["code"] == "展开" and rule["count"] == rule["total"] == 1
    assert set(rule["earlier"]) == {first, copy}
    act(desk, "withdraw", version_id=latest)
    for tail in ("上午", "傍晚"):
        page = review(desk, paste(desk, tail, tail + TEXT), monkeypatch)
    rule, = page["rules"]
    assert rule["state"] == "稳定" and rule["count"] == 3
    assert trial(desk) == [memory.RULES["精简"]]
    act(desk, "withdraw", version_id=copy)
    assert trial(desk) == [memory.RULES["精简"]]
    act(desk, "withdraw", version_id=first)
    assert not trial(desk) and not desk.objects("content_release")


def test_distinct_bodies_with_the_same_title_and_body_concatenation_stay_independent(desk, monkeypatch):
    review(desk, paste(desk, "采访", "现场记录"), monkeypatch)
    page = review(desk, paste(desk, "采访现场", "记录"), monkeypatch)
    rule, = page["rules"]
    assert rule["count"] == rule["total"] == 2


def test_different_editions_of_the_same_work_keep_their_shared_root_when_a_copy_is_pasted(desk, monkeypatch):
    for index, text in enumerate([TEXT, "傍晚。" + TEXT]):
        key = desk.put("content", dict(title=f"记录{index}", body=text, platform=SITE,
                                       revision_root_id="one-work", writing_skill={"scene": SCENE}))
        entry = next(row for row in book.catalog(desk, SITE)["works"] if row["id"] == key)
        original = act(desk, "import", article=key, content_revision=entry["revision"])["selected"]
        review(desk, original, monkeypatch)
    page = review(desk, paste(desk, "原文副本"), monkeypatch)
    rule, = page["rules"]
    assert rule["count"] == rule["total"] == 1 and len(rule["earlier"]) == 2


def test_structure_only_choices_do_not_hide_available_text_for_the_same_scene(desk):
    for index in range(2):
        key = desk.put("content", dict(title=f"记录{index}", body=f"数据{index}", platform=SITE,
                                       analysis_context={"private": "仅限原文"}, writing_skill={"scene": SCENE}))
        mark(desk, key, action="feedback", rating="reference")
    act(desk, "library_add", entries=[dict(title="可读正文", body=TEXT, scene=SCENE)])
    skill, pool, _ = prefs.writing_inputs(desk, desk.policy()[1], SITE, "如何采访")
    assert [row["body"] for row in pool if "body" in row] == [TEXT]
    assert all(set(row) == {"scene", "length"} for row in pool if "body" not in row)
    assert len(skill["examples"]) == 2 and "数据" not in str(pool)


def test_reference_selection_skips_copies_before_filling_both_slots_and_keeps_each_selection(desk):
    distinct = paste(desk, "另一篇", "他重新接好了灯管。")
    act(desk, "reference", version_id=distinct)
    for name in ("门口", "灯光"):
        act(desk, "reference", version_id=paste(desk, name))
    key = desk.put("content", dict(title="店招", body=TEXT, platform=SITE, writing_skill={"scene": SCENE}))
    mark(desk, key, action="feedback", rating="reference")
    act(desk, "library_add", entries=[dict(title="傍晚", body=TEXT, scene=SCENE)])

    def verify():
        skill, pool, _ = prefs.writing_inputs(desk, desk.policy()[1], SITE, "如何采访")
        for refs in (pool, skill["examples"], inputs(desk)["writing_skill"]["examples"]):
            assert len(refs) == 2
            assert {row["body"] for row in refs} == {TEXT, "他重新接好了灯管。"}
            assert all(set(row) == {"title", "body", "scene"} for row in refs)

    verify()
    mark(desk, key, action="feedback", rating="remove")
    entry, = book.catalog(desk, SITE)["library"]
    act(desk, "library_toggle", example_id=entry["id"])
    verify()
    assert all(item["versions"][0]["reference"] for item in book.catalog(desk, SITE)["sessions"])


def test_other_scene_fallback_cannot_repeat_the_same_opening_or_displace_an_independent_example(desk):
    other = "采访结束时，他伸手关掉了灯。"
    for title, scene, body in [("收尾", "日常记录", other), ("日常", "日常记录", TEXT), ("采访", SCENE, TEXT)]:
        key = act(desk, "paste", scene=scene, title=title, body=body)["selected"]
        act(desk, "reference", version_id=key)
    skill, _, _ = prefs.writing_inputs(desk, desk.policy()[1], SITE, "如何采访")
    assert [row["body"] for row in skill["examples"]] == [TEXT, other]
    assert [row["body"] for row in inputs(desk)["writing_skill"]["examples"]] == [TEXT, other]
    samples = [dict(title="高分副本", scene=SCENE, body=TEXT, score=5),
               dict(title="高分新作", scene=SCENE, body="店门从里面打开了。", score=4)]
    application.apply(skill, {SCENE: {"samples": samples}}, SCENE, drafting=True)
    assert [row["title"] for row in skill["examples"]] == ["采访", "高分新作"]


def test_new_star_only_review_cannot_leave_an_older_automatic_exemplar_active(desk):
    version, policy = desk.policy()
    with desk.connection() as db:
        data, current, _, _ = book.load(desk, db, SITE, version, policy)
        item = book.create(data, "招牌", SCENE, {}, "自由试写")
        first = book.append(item, "灯光", TEXT, "AI")
        second = book.append(item, "入夜", TEXT + "店里很暗。", "AI", first["id"])
        for row, stars in [(first, 5), (second, 1)]:
            coach.correction(row, item, dict(score=stars, range="当前场景"))
            coach.learn(data, row, dict(summary="仅评分", signals=["展开"]))
        book.save(db, data, current)
    assert not plan(desk)
    act(desk, "withdraw", version_id=second["id"])
    assert plan(desk)["samples"][0]["title"] == "灯光"
    assert not book.catalog(desk, SITE)["rules"]

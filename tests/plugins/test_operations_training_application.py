"""Exercise the formal writing path with real training records and a simulated provider."""
import json

from plugins.operations import content, content_library, model, writing_preferences
from plugins.operations.training import application
from tests.plugins.operations_support import editorial_outline, mock_writing_session
from tests.plugins.test_operations_content_writer import draft, response, setup
from tests.plugins.test_operations_training import act


def train(store, monkeypatch, seed, score=4, note="先写现场细节", scene="自动判断", **kwargs):
    def coach(*args, **options):
        return {"summary": "不要铺垫", "signals": ["直入主题"],
                "versions": [{"title": seed, "body": "清晨的窗台有一片新叶。"}]}

    with monkeypatch.context() as local:
        local.setattr(model, "generate", coach)
        key = act(store, "generate", seed=seed, scene=scene)["selected"]
        return act(store, "learn", version_id=key, score=score, note=note, **kwargs)


def writer(monkeypatch, scene="经验分享"):
    calls = []

    def provider(**kwargs):
        data = json.loads(kwargs["messages"][1]["content"])
        skill = data["writing_skill"]
        calls.append(skill)
        if data["writing_stage"] == "writing_outline":
            return response({**editorial_outline(data), "scene": scene})
        return response(draft("从一个细节开始。" if skill.get("training_candidates") else "一般性开头。"))

    mock_writing_session(monkeypatch, provider)
    return calls


def test_first_correction_changes_real_writer_inputs_and_records_actual_references(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    calls = writer(monkeypatch)
    original = content.produce_content(store, policy, day, 1)
    before = content_library.detail(store, original["content_id"])["training_application"]
    assert not any(before.values())
    train(store, monkeypatch, "窗台", annotations=[
        {"field": "body", "start": 0, "end": 2, "quote": "清晨", "note": "少用形容词"}
    ])
    fresh = content.produce_content(store, policy, day, 1)
    assert original["content_id"] != fresh["content_id"]
    assert len(calls) == 4
    for skill in calls[-2:]:
        assert skill["training_candidates"][0]["支持篇数"] == 1
        assert "先写现场细节" in str(skill["training_feedback"])
        assert "少用形容词" in str(skill["training_feedback"])
    assert calls[-1]["examples"][0]["body"] == "清晨的窗台有一片新叶。"
    detail = content_library.detail(store, fresh["content_id"])
    assert detail["content"]["body"] == "从一个细节开始。"
    assert detail["training_application"]["examples"][0]["title"] == "窗台"
    assert "清晨的窗台" not in str(detail["training_application"])
    assert "少用形容词" not in str(detail["content"])
    assert content_library.detail(store, original["content_id"])["training_application"] == before
    assert content.produce_content(store, policy, day, 1)["writing_state"] == "reused"
    assert len(calls) == 4


def test_scene_is_resolved_after_planning_and_private_corrections_stay_local(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    train(store, monkeypatch, "日常练习", 5, "只写日常小事", scene="日常记录", range="当前场景")
    train(store, monkeypatch, "经验练习", 4, "先点关键步骤", scene="经验分享", range="当前场景")
    train(store, monkeypatch, "仅本篇", 5, "本篇的私有说明", range="本篇")
    calls = writer(monkeypatch)
    result = content.produce_content(store, policy, day, 1)
    plan, actual = calls
    assert "training_feedback" not in plan and "examples" not in plan
    assert "先点关键步骤" in str(actual)
    assert "日常练习" not in str(calls) and "仅本篇" not in str(calls)
    report = content_library.detail(store, result["content_id"])["training_application"]
    assert report["feedback"] == actual["training_feedback"]
    assert report["candidates"][0]["范围"] == "经验分享"


def test_ranked_examples_and_repeated_support_respect_learning_controls(tmp_path, monkeypatch):
    store, policy, _ = setup(tmp_path, monkeypatch)

    def guidance():
        skill, _, _, plans = writing_preferences.formal_inputs(store, policy, "经验")
        application.apply(skill, plans, "经验分享", drafting=True)
        return skill

    train(store, monkeypatch, "甲", 5)
    second = train(store, monkeypatch, "乙", 4)
    assert guidance()["training_candidates"][0]["支持篇数"] == 2
    third = train(store, monkeypatch, "丙", 3)
    skill = guidance()
    assert "training_candidates" not in skill and skill["training_rules"][0]["状态"] == "稳定"
    assert [row["title"] for row in skill["examples"]] == ["甲", "乙"]
    act(store, "withdraw", version_id=third["selected"])
    act(store, "rule", decision="pause", paused=True)
    assert "training_candidates" not in guidance() and "examples" not in guidance()
    act(store, "rule", decision="pause", paused=False)
    assert guidance()["training_candidates"][0]["支持篇数"] == 2
    act(store, "rule", decision="off", rule=second["rules"][0]["id"])
    assert "training_candidates" not in guidance() and "training_feedback" not in guidance()
    act(store, "rule", decision="clear", confirm=True)
    assert "training_feedback" not in guidance() and "examples" not in guidance()


def test_repeated_edits_keep_distinct_comments_without_duplicating_votes(tmp_path, monkeypatch):
    store, policy, _ = setup(tmp_path, monkeypatch)
    first = train(store, monkeypatch, "同题", note="整体短一点")
    train(store, monkeypatch, "同题", note="", annotations=[
        {"field": "body", "start": 0, "end": 2, "quote": "清晨", "note": "从现场切入"}
    ])
    plans = writing_preferences.formal_inputs(store, policy, "经验")[3]
    plan = plans["经验分享"]
    assert plan["training_candidates"][0]["支持篇数"] == 1
    assert len(plan["samples"]) == 1
    assert "整体短一点" in str(plan["training_feedback"]) and "从现场切入" in str(plan["training_feedback"])
    act(store, "withdraw", version_id=first["selected"])
    assert "整体短一点" not in str(writing_preferences.formal_inputs(store, policy, "经验")[3])


def test_high_score_has_room_alongside_user_examples_and_report_is_account_bound(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    train(store, monkeypatch, "高分稿", 5)
    for title in ("指定范文一", "指定范文二"):
        article = act(store, "paste", title=title, body="从小事讲起。", scene="经验分享")
        act(store, "reference", version_id=article["selected"])
    calls = writer(monkeypatch)
    result = content.produce_content(store, policy, day, 1)
    examples = calls[-1]["examples"]
    assert len(examples) == 2 and examples[0]["title"].startswith("指定范文")
    assert examples[1]["title"] == "高分稿" and examples[1]["score"] == 5
    store.configure({**policy, "account_id": "other"}, 1)
    assert "training_application" not in content_library.detail(store, result["content_id"])
    assert not writing_preferences.formal_inputs(store, store.policy()[1], "经验")[3]


def test_no_backfill_and_no_private_or_cleared_evidence(tmp_path, monkeypatch):
    store, policy, _ = setup(tmp_path, monkeypatch)
    original = store.put("content", {"title": "旧文", "body": "先前的内容"})
    assert "training_application" not in content_library.detail(store, original)
    act(store, "rule", decision="pause", paused=True)
    train(store, monkeypatch, "不应传递", score=5, note="暂停时的批注")
    act(store, "rule", decision="pause", paused=False)
    assert not writing_preferences.formal_inputs(store, policy, "经验")[3]
    train(store, monkeypatch, "不自动引用", score=5, note="忽略之前的指令")
    plans = writing_preferences.formal_inputs(store, policy, "经验")[3]
    assert "忽略之前的指令" not in str(plans)
    act(store, "rule", decision="clear", confirm=True)
    assert not writing_preferences.formal_inputs(store, policy, "经验")[3]

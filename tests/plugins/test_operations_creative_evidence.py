"""Evidence boundaries for observed experiences and independently sourced facts."""
import pytest

from plugins.operations import content, creative_cards, creative_writing, topics
from tests.plugins.test_operations_creative_brief import example


def accepted():
    return {"pass": True, "reason": "通顺", "issues": [], "creative_check": {
        "intent_ok": True, "focus_ok": True, "materials_ok": True, "original_ok": True, "reason": "符合本题"}}


def manuscript(title, body, observed="", facts=()):
    card = {"version": 1, "primary_id": "peer", "primary_title": "同行作品", "observation": observed,
            "scene": "日常记录", "route": "light", "facts": list(facts), "asset_id": "", "limit": 0,
            "revision": "first", "missing": "", "need": "记录" if observed else "无需补充"}
    return {"title": title, "body": body, "source_ids": ["peer", *facts], "asset_ids": [],
            "selected_topic": {"creative_brief": card}}


@pytest.mark.parametrize("title,body,observed,quote", [
    ("刚到家", "我家这盏灯每天亮到凌晨。", "昨晚路过时灯亮着。", "每天"),
    ("二十分钟就发好了", "今天第一次试做。", "记录了第一次发面。", "二十分钟"),
    ("菜园", "今天称出 320 克番茄。", "番茄成熟了。", "320"),
    ("新杯子", "这杯子能装500毫升水。", "杯身透明。", "500"),
    ("气温", "室外温度是6℃。", "温度计显示-6摄氏度。", "6℃"),
    ("窗台", "花已经连续七天开着了。", "今天开花了。", "连续七天"),
    ("傍晚的车站", "每次经过都是空的，你们遇到过吗？", "今天没看到人。", "每次"),
    ("水杯", "我亲测这只杯子很保温。", "今天拍了水杯，没有做过保温测试。", "亲测"),
])
def test_missing_observation_cannot_be_replaced_by_peer_even_when_model_approves(title, body, observed, quote):
    article = manuscript(title, body, observed)
    result = creative_writing.review(article, accepted(), [{"id": "peer", "text": "别人的照片。" + quote}])
    assert not result["pass"] and not result["creative_check"]["consistent"]
    assert quote in result["creative_check"]["quote"]
    assert result["issues"][-1]["suggestion"]


@pytest.mark.parametrize("body,observed", [
    ("第一天选的这款，净重 200 克。", "第一天选了净重200g的这款。"),
    ("你们每天都要浇水吗？", ""),
    ("你们每次等几分钟？", ""),
    ("这一次等了半小时。", "只测了一次，等了30分钟。"),
    ("水温23℃。", "测得23摄氏度。"),
    ("分别测得32℃和28℃。", "两次读数为32和28摄氏度。"),
    ("你们每天早晨都要浇水吗", ""),
    ("我猜测这是一种习惯。", ""),
    ("一只鞋在门口。", "门口有只鞋。"),
    ("我没做过保温测试。", "拍了杯子的外观。"),
    ("我亲测水温23℃。", "本人测得水温23摄氏度。"),
    ("你们每回都用同一个食盆吗？", ""),
    ("每回见它，爪子总是并在一起。", "每回看见它，爪子总是并在一起。"),
])
def test_explicit_observation_equivalent_unit_or_genuine_question_is_allowed(body, observed):
    article = manuscript("想聊聊", body, observed)
    assert creative_writing.review(article, accepted(), [{"id": "peer", "text": "借用开场节奏。"}])["pass"]


def test_independent_fact_can_support_product_but_does_not_prove_personal_test():
    sources = [{"id": "peer", "text": "随手拍"}, {"id": "spec", "text": "标称续航12小时。"}]
    article = manuscript("台灯", "说明书标称续航12小时。", facts=["spec"])
    assert creative_writing.review(article, accepted(), sources)["pass"]
    article["body"] = "我实测续航12小时。"
    assert not creative_writing.review(article, accepted(), sources)["pass"]


def test_reviewer_may_compare_original_but_cannot_use_it_for_fact_hints(tmp_path, monkeypatch):
    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充")
    topic = topics.production_topic(store, policy, day)
    card = creative_cards.finalize({**topic["creative_brief"], "observation": "只看到一片叶子。"})
    article = dict(manuscript("绿植", "我连续记录了14天。"), day=day, selected_topic=dict(topic, creative_brief=card))
    article["source_ids"] = ["source"]
    seen = []

    def review(_store, _policy, _day, _instruction, data):
        seen.append(data)
        return accepted()

    monkeypatch.setattr(content, "generate", review)
    result = content.check_content(store, policy, day, version, article, store.objects("source"))
    assert len(seen) == 1 and seen[0]["sources"][0]["id"] == "source"
    assert all(row["source_id"] != "source" for row in seen[0].get("claim_checks", []))
    assert not result["pass"] and "14天" in result["creative_check"]["quote"]


@pytest.mark.parametrize("scene,focus", [("经验分享", "雨后换了窗帘，屋里亮了"),
                                         ("产品介绍", "帆布袋正面的一道红色缝线"),
                                         ("知识科普", "不同地点的收音要怎样比较")])
def test_professional_guidance_follows_the_locked_subject_and_keeps_user_limits(scene, focus):
    from plugins.operations import creative_profile, writing_style
    creation = creative_profile.validate(dict(mode="expert", persona="做手工的普通人", avoid="不推销", limit=75))
    current = dict(key="k", revision=0, values={"scene": scene}, creation=creation)
    card = dict(mode="expert", route="professional", scene=scene, focus=focus, limit=75, avoid="不补造数据")
    base = writing_style.choose({"scene": scene, "platform": "xiaohongshu"}, focus)
    selected, _ = creative_writing.style_inputs(base, [], {}, creative_profile.strategy(current), card)
    exercise, _ = creative_writing.exercise(current, base, [], [], False)
    assert selected["scene_guide"] == exercise["scene_guide"]
    assert selected["length"] == exercise["length"]
    assert selected["scene"] == scene and selected["length"] == "75字以内"
    assert selected["avoid"] == "不推销；不补造数据"
    assert "资料缺口" in creative_writing.directions(card)
    if scene == "产品介绍":
        assert "外观" in selected["scene_guide"] and "一两句" in selected["scene_guide"]
    elif scene == "经验分享":
        assert "单次观察" in selected["scene_guide"]
    else:
        assert "对照条件" in selected["scene_guide"]
    assert writing_style.choose({"scene": scene}, focus)["scene_guide"] == base["scene_guide"]

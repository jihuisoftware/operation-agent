"""An assessment is an editorial suggestion, never evidence or publishing authority."""
import pytest

from plugins.operations import daily_tasks, topics
from plugins.operations.outcomes import StageSkipped
from plugins.operations.training import proposals
from tests.plugins.operations_support import approved_image
from tests.plugins.test_operations_creative_brief import configure
from tests.plugins.test_operations_creative_training import workspace


def idea(title, state="可写", *, scene="互动求助", need="无需补充", points=20, focus=""):
    item = dict(title=title, reason="与读者讨论", source_ids=["source"], scene=scene, need=need,
                intent="请读者分享经验", focus=focus or title,
                scores=dict(fit=points, material=points, novelty=points, value=points))
    if state:
        item["sharing"] = dict(decision=state, detail="想弄清" + title, reason="读者可以按自己的经历回答")
    return item


@pytest.fixture
def plan(tmp_path, monkeypatch):
    store, policy, day = workspace(tmp_path, monkeypatch)
    configure(store, "auto")
    calls = []
    rows = []

    def generate(owner, config, date, instruction, data, **kwargs):
        calls.append(data)
        return {"topics": rows}

    monkeypatch.setattr(topics, "generate", generate)
    return store, policy, day, rows, calls


def run(plan, *, force=False):
    store, policy, day, *_ = plan
    topics.generate_topics(store, policy, day, store.policy()[0], force=force)
    return proposals.catalog(store)


def lock(plan, menu, title, **changes):
    index = next(i for i, item in enumerate(menu["candidates"]) if item["title"] == title)
    return topics.select(plan[0], dict(version=menu["version"], brief_id=menu["brief_id"],
                         candidate_index=index, creative_stamp=menu["creative_stamp"], creative=changes))


def test_value_before_score_and_manual_recovery_without_another_model_call(plan):
    store, policy, day, rows, calls = plan
    rows.extend([idea("高分但无判断", None), idea("缺照片", "本轮跳过", scene="趣事分享", need="实拍"),
                 idea("不值得展开", "本轮跳过"), idea("有争议的提问", "待本人判断"), idea("共用食盆怎么区分", points=3)])
    menu = run(plan)
    current = topics.production_topic(store, policy, day)
    assert current["title"] == "共用食盆怎么区分"
    assert current["creative_brief"]["sharing"]["form"] == "真问题"
    assert daily_tasks.writing_demand(store, policy, day)[2] == current
    states = {row["title"]: row["creative_brief"]["sharing"]["state"] for row in menu["candidates"]}
    assert states == {"高分但无判断": "待本人判断", "缺照片": "待补素材", "不值得展开": "本轮跳过",
                      "有争议的提问": "待本人判断", "共用食盆怎么区分": "可写"}
    assert [row["title"] for row in menu["candidates"] if "trial" in row] == [current["title"]]
    assert len(calls) == 1
    picked = lock(plan, menu, "不值得展开", focus="两只吃饭速度不同，怎样区分食量")
    assert topics.production_topic(store, policy, day)["id"] == picked["id"]
    assert picked["creative_brief"]["sharing"]["state"] == "可写"
    assert picked["creative_brief"]["sharing"]["decision"] == "本轮跳过"
    assert proposals.catalog(store)["selected"]["trial"]
    assert len(calls) == 1 and not store.objects("content") and not store.objects("content_release")


def test_no_auto_pick_for_unknown_or_unsubstantiated_judgment_and_no_replanning_loop(plan):
    store, policy, day, rows, calls = plan
    rows.extend([idea("仅有高分", None), idea("内容为空"), idea("来历不明")])
    rows[1]["sharing"].update(detail="", kept=True, state="可写")
    rows[2]["sharing"].update(decision="随意", kept=True)
    menu = run(plan)
    assert not daily_tasks.choose_topic(store, policy, day)
    with pytest.raises(StageSkipped, match="本人判断"):
        topics.production_topic(store, policy, day)
    assert not any("trial" in item for item in menu["candidates"])
    assert run(plan)["brief_id"] == menu["brief_id"]
    assert len(calls) == 1
    selected = lock(plan, menu, "仅有高分", focus="同一只食盆怎样区分两只吃了多少")
    assert topics.production_topic(store, policy, day)["id"] == selected["id"]
    assert not store.objects("content")


def test_duplicate_rewordings_are_explained_and_never_fill_a_second_daily_slot(plan):
    store, policy, day, rows, _ = plan
    rows.extend([idea("食量怎么看", focus="两只共用食盆"), idea("谁多吃了一口", focus="两只共用食盆")])
    menu = run(plan)
    first, second = menu["candidates"]
    assert first["creative_brief"]["sharing"]["state"] == "可写"
    assessment = second["creative_brief"]["sharing"]
    assert assessment["state"] == "本轮跳过" and "重复" in assessment["reason"]
    assert "trial" not in second
    assert topics.writing_choice(store, policy, day, *topics.catalog_snapshot(store, policy, day),
                                 used={first["title"]}) is None
    chosen = lock(plan, menu, second["title"], focus="只谈不同食盆摆放对观察的影响")
    assert topics.production_topic(store, policy, day)["title"] == chosen["title"]


def test_photo_and_observation_outrank_the_model_and_refresh_preserves_explicit_choice(plan):
    store, policy, day, rows, calls = plan
    image = approved_image(store)
    rows.append(idea("前爪的反差", "本轮跳过", scene="趣事分享", need="实拍"))
    menu = run(plan)
    card = menu["candidates"][0]["creative_brief"]
    assert card["sharing"]["state"] == "待补素材" and card["sharing"]["form"] == "实拍配文"
    assert "实拍" in card["sharing"]["gap"]
    with pytest.raises(ValueError):
        lock(plan, menu, rows[0]["title"], asset_id=image, observation="两只前爪并拢", confirmed=False)
    with pytest.raises(ValueError):
        lock(plan, menu, rows[0]["title"], need="无需补充")
    chosen = lock(plan, menu, rows[0]["title"], asset_id=image, observation="两只前爪并拢", confirmed=True)
    rows[:] = [idea("新题")]
    run(plan, force=True)
    assert topics.production_topic(store, policy, day)["id"] == chosen["id"]
    assert chosen["creative_brief"]["sharing"]["state"] == "可写" and len(calls) == 2

def test_daily_refill_keeps_existing_hold_until_evidence_or_explicit_retry_changes(plan):
    store, policy, day, rows, calls = plan
    rows.append(idea("话题是否有趣", "待本人判断"))
    menu = run(plan)
    store.daily_slot = "daily:topics"
    assert not daily_tasks.choose_topic(store, policy, day)
    assert run(plan)["brief_id"] == menu["brief_id"]
    assert len(calls) == 1
    rows[:] = [idea("多久轮换食盆")]
    rerun = run(plan, force=True)
    assert len(calls) == 2 and rerun["brief_id"] != menu["brief_id"]
    assert daily_tasks.choose_topic(store, policy, day)["title"] == "多久轮换食盆"


def test_daily_rewording_of_a_completed_angle_is_held_across_batches(plan):
    store, policy, day, rows, _ = plan
    version = store.configure(dict(policy, draft_goal=2), store.policy()[0])
    rows.append(idea("怎么判断进食量", focus="同一只盆怎样分辨食量"))
    run(plan)
    choice = topics.production_topic(store, policy, day)
    store.put("content", dict(day=day, scope_topic=policy["topic"], selected_topic=choice,
              ready=True, manual=True, title="上一篇成稿", state="pending_review", body="前一篇。"))
    store.daily_slot = "daily:topics"
    rows[:] = [idea("换标题问食量", focus="同一只盆怎样分辨食量"), idea("饮水器放哪里", points=4)]
    topics.generate_topics(store, store.policy()[1], day, version)
    current = topics.catalog(store)["candidates"]
    assert [item["creative_brief"]["sharing"]["state"] for item in current] == ["可写", "本轮跳过"]
    assert daily_tasks.choose_topic(store, store.policy()[1], day)["title"] == "饮水器放哪里"


def test_manual_recovery_still_checks_latest_evidence_and_keeps_badges_out_of_the_prompt(plan):
    from plugins.operations.model_inputs import selected_topic

    store, _, _, rows, _ = plan
    rows.append(idea("换窝的第一晚", "待本人判断", scene="经验分享", need="记录"))
    menu = run(plan)
    with pytest.raises(ValueError, match="记录"):
        lock(plan, menu, rows[0]["title"])
    selected = lock(plan, menu, rows[0]["title"], observation="放进旧垫子后当晚睡在里面。", confirmed=True)
    card = selected_topic(selected)["creative_brief"]
    assert card["form"] == "单次观察" and "不推广" in card["division"]
    assert "待本人判断" not in str(card) and "sharing" not in card
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id='source'")
    with pytest.raises(ValueError, match="资料|依据"):
        lock(plan, menu, rows[0]["title"], observation="同样一条观察", confirmed=True)
    assert topics.catalog(store)["selected"]["id"] == selected["id"]

def test_same_number_of_topics_does_not_hide_a_fall_in_writable_ideas(plan):
    from plugins.operations import run_receipts
    from plugins.operations.run_comparison import compare

    store, _, day, rows, _ = plan
    runs = []
    for index, decision in enumerate(("可写", "待本人判断")):
        rows[:] = [idea("怎么判断进食量", decision)]
        run_id = store.start_run(day, "topics", f"manual:round{index}", store.policy()[0])
        run(plan, force=True)
        store.finish_run(run_id, "completed")
        runs.append(run_id)

    initial, held = [run_receipts.read(store, key)["run"]["output"]["counts"] for key in runs]
    assert initial["candidates"] == held["candidates"] == 1
    assert initial["writable"] == 1 and held["writable"] == 0 and held["needs_judgment"] == 1
    flags = compare(store, runs[-1], runs[0])["change"]["flags"]
    assert flags.count("output_lower") == 1 and "output_unknown" not in flags

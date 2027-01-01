"""Locked briefs must survive the actual topic, draft and revision pipelines."""
import json

import pytest

from plugins.operations import content, topics, writing_preferences
from plugins.operations.outcomes import StageSkipped
from tests.plugins.operations_support import approved_image, mock_writing_session
from tests.plugins.test_operations_content_writer import draft, response, setup


def configure(store, mode="peer", **extra):
    prefs = writing_preferences.catalog(store, "xiaohongshu")
    return writing_preferences.update(store, dict(platform="xiaohongshu", stamp=prefs["stamp"], action="creation",
                                                  creation={"mode": mode, **extra}))


def example(tmp_path, monkeypatch, focus="前爪并拢", need="实拍", factory=setup, study_card=None):
    store, policy, day = factory(tmp_path, monkeypatch)
    policy["modules"]["peer_study"] = True
    version = store.configure(policy, 1)
    policy = store.policy()[1]
    row = store.objects("organized_source")[0]
    store.put("peer_insight", dict(day=day, scope_topic=policy["topic"], source_id="source",
              organization_id=row["id"], likes="200", technique="把普通动作说得郑重", angle="动作反差",
              card=study_card or dict(scene="趣事分享", intent="分享趣味瞬间", focus=focus, need=need, avoid="不要追问数字")))
    configure(store)
    candidate = dict(title="喝口水还得站军姿", reason="反差", source_ids=["source"], primary_id="source",
                     sharing=dict(decision="可写", detail=focus, reason="普通动作与郑重语气有反差"),
                     scene="互动求助", focus="饮水量", need="无需补充", scores={"fit": 24, "material": 20, "novelty": 18, "value": 26})
    monkeypatch.setattr(topics, "generate", lambda *args, **kwargs: {"topics": [candidate]})
    topics.generate_topics(store, policy, day, version)
    return store, policy, day, version


@pytest.mark.parametrize("focus,need,observation,copy", [
    ("喝水的姿势", "实拍", "喝水时两只前爪并拢", "小手放得挺规矩。"),
    ("自然发生的连续动作", "实拍", "玩偶扶正后被路过的小家伙拱倒", "扶正。路过。一拱。又倒了。"),
    ("称重时的反差", "记录", "今天称重 380 克，昵称小豆丁", "小豆丁，今天 380 克。"),
])
@pytest.mark.parametrize("supplied", [True, False])
def test_six_reference_cases(tmp_path, monkeypatch, focus, need, observation, copy, supplied):
    store, policy, day, version = example(tmp_path, monkeypatch, focus, need)
    catalog = topics.catalog(store)
    card = catalog["candidates"][0]["creative_brief"]
    assert card["scene"] == "趣事分享" and card["focus"] == focus and card["need"] == need
    assert card["primary_id"] == "source"
    if not supplied:
        with pytest.raises(StageSkipped, match="待补"):
            content.produce_content(store, policy, day, version)
        assert not store.objects("content")
        return
    asset = approved_image(store)
    chosen = topics.select(store, dict(version=version, brief_id=catalog["brief_id"], candidate_index=0,
                          creative_stamp=catalog["creative_stamp"], creative={"observation": observation, "title": focus,
                          "asset_id": asset, "confirmed": True}))
    calls = []

    def provider(**options):
        data = json.loads(options["messages"][1]["content"])
        calls.append(data)
        assert data["writing_stage"] == "writing_draft"
        brief = data["selected_topic"]["creative_brief"]
        assert brief["scene"] == "趣事分享" and brief["focus"] == focus
        assert brief["observation"] == observation
        assert data["writing_skill"]["scene"] == "趣事分享"
        assert "Skill Runtime" not in str(data["sources"])
        return response({**draft(copy), "title": focus})

    mock_writing_session(monkeypatch, provider)
    result = content.produce_content(store, policy, day, version)
    assert len(calls) == 1
    saved = next(row for row in store.objects("content") if row["id"] == result["content_id"])
    assert saved["require_operator_release"] and saved["selected_topic"]["creative_brief"] == chosen["creative_brief"]
    assert asset in saved["asset_ids"]
    assert saved["body"] == copy
    assert not store.objects("content_release")
    assert content.produce_content(store, policy, day, version)["writing_state"] == "reused"
    assert len(calls) == 1


def test_turning_a_joke_into_questions_cannot_pass_or_schedule_with_a_high_score(tmp_path, monkeypatch):
    from plugins.operations import automatic_review, creative_writing, review_policy

    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充")
    topic = topics.production_topic(store, policy, day)
    card = topic["creative_brief"]
    article = dict(draft("饮水器挂多高？换水频率呢？"), title="一天喝多少水才正常", day=day, selected_topic=topic)
    seen = []

    def review(owner, rules, today, instruction, data):
        seen.append(data["content"]["selected_topic"]["creative_brief"])
        return {"pass": True, "issues": [], "scores": {"evidence": 100},
                "creative_check": {"intent_ok": False, "focus_ok": False, "materials_ok": True,
                                   "original_ok": True, "reason": "趣事变成设备参数调查", "quote": "换水频率呢？"}}

    monkeypatch.setattr(content, "generate", review)
    quality = content.check_content(store, policy, day, version, article, store.objects("source"))
    assert quality["pass"] is False and quality["issues"][0]["code"] == "creative"
    assert seen[0]["focus"] == card["focus"]
    assert not creative_writing.review(article, {"pass": True})["pass"]
    with pytest.raises(ValueError, match="人工"):
        automatic_review.evaluate(store, article, review_policy.get(store))
    assert not store.objects("content_release")


def test_distribution_deprioritizes_repetition_and_does_not_fill_missing_slots():
    from collections import Counter
    from plugins.operations import creative_cards, creative_profile

    buckets = {scene: [dict(creative_brief={"scene": scene, "missing": ""}) for _ in range(20)]
               for scene in creative_profile.MIX}
    ranked = creative_cards.arrange(buckets, creative_profile.MIX, [])[:20]
    assert Counter(row["creative_brief"]["scene"] for row in ranked) == {
        "日常记录": 6, "趣事分享": 5, "互动求助": 5, "经验分享": 3, "知识科普": 1}
    assert creative_profile.order(creative_profile.MIX, ["互动求助", "互动求助"])[0] != "互动求助"


def test_only_matching_examples_and_user_edits_reach_the_locked_scene():
    from plugins.operations import creative_writing

    strategy = dict(persona="日常分享", background="", avoid="不提问",
                    edits=[dict(scene="趣事分享", before="相信大家", after="突然发现")])
    card = dict(scene="趣事分享", mode="example", limit=40, route="light", avoid="")
    plans = {"趣事分享": {"training_candidates": [{"写法": "提问收尾", "范围": "当前平台"}],
                       "samples": [{"title": "低优先级", "scene": "趣事分享"}]}}
    refs = [{"scene": "互动求助", "title": "求助示例", "body": "谁有经验？"}, {"scene": "趣事分享", "length": 80},
            {"scene": "趣事分享", "title": "用户示范一", "body": "原来你在这儿。"},
            {"scene": "趣事分享", "title": "用户示范二", "body": "给它碰上了。"}]
    skill, excluded = creative_writing.style_inputs({}, refs, plans, strategy, card)
    assert [row["title"] for row in skill["examples"]] == ["用户示范一", "用户示范二"]
    assert skill["edit_pairs"][0]["after"] == "突然发现"
    assert not skill["training_candidates"] and excluded
    with pytest.raises(StageSkipped, match="范文"):
        creative_writing.style_inputs({}, refs[:2], plans, strategy, card)


def test_stale_preference_and_removed_asset_block_selected_card(tmp_path, monkeypatch):
    store, policy, day, version = example(tmp_path, monkeypatch)
    asset = approved_image(store)
    catalog = topics.catalog(store)
    body = dict(version=version, brief_id=catalog["brief_id"], candidate_index=0, creative_stamp=catalog["creative_stamp"],
                creative={"asset_id": asset, "confirmed": True, "observation": "确认照片"})
    topics.select(store, body)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (asset,))
    with pytest.raises(StageSkipped, match="授权"):
        content.produce_content(store, policy, day, version)
    configure(store, persona="新的口吻")
    assert not topics.catalog(store)["candidates"]
    with pytest.raises(ValueError, match="变化"):
        topics.select(store, body)


def test_static_images_are_bounded_and_revocation_fences_model_request(tmp_path, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from plugins.operations import peer_visual

    store, policy, day = setup(tmp_path, monkeypatch)
    _, policy = store.policy()
    configure(store, study_images=True, vision=True)
    stamp = peer_visual.consent(store, policy)
    samples = [({"id": "origin", "title": "题目", "image_consent": stamp,
                 "peer_images": ["https://img.xhscdn.com/one", "https://img.xhscdn.com/two"]}, "key", "1")]
    output = BytesIO()
    Image.new("RGB", (32, 32), "white").save(output, format="PNG")
    monkeypatch.setattr(peer_visual.source_media, "download", lambda url: output.getvalue())
    calls = []

    def generate(*args, **kwargs):
        calls.append(kwargs)
        assert "https://" not in str(args[-1])
        return {"images": [{"index": 1, "detail": "白色", "relation": "用图展示", "unknown": "动作"}]}

    monkeypatch.setattr(peer_visual.model, "generate", generate)
    monkeypatch.setattr(peer_visual, "vision_available", lambda: False)
    assert peer_visual.study(store, policy, day, samples, lambda: None) == {}
    assert not calls
    monkeypatch.setattr(peer_visual, "vision_available", lambda: True)
    notes = peer_visual.study(store, policy, day, samples, lambda: None)
    assert notes["origin"][0]["detail"] == "白色"
    assert len(calls) == 1 and len(calls[0]["image_parts"]) == 1 and calls[0]["evidence_only"]
    configure(store, study_images=True, vision=False)
    assert peer_visual.study(store, policy, day, samples, lambda: None) == {}
    assert len(calls) == 1
    for unsafe in ("https://example.org/picture", "https://img.xhscdn.com/image?token=secret", "file:///image"):
        with pytest.raises(ValueError):
            peer_visual.validate_urls([unsafe])


@pytest.mark.parametrize("visual", [False, True])
def test_trial_draft_and_revision_share_original_card_and_stop_for_human(tmp_path, monkeypatch, visual):
    from plugins.operations import content_library, creative_cards
    from tests.plugins.operations_support import mock_content_model
    from tests.plugins.test_operations_content_autorepair import configured

    observation = {"page": 1, "detail": "参考中有蓝色水壶", "relation": "画面表现动作", "unknown": "未核实动机"}
    role = "照片呈现动作，标题点明反差，正文留白"
    raw = dict(scene="趣事分享", intent="分享趣味瞬间", focus="前爪并拢", need="实拍",
               rhythm="一句停住", image_role=role, fit_reason="适合喜欢轻松日常的读者")
    card = creative_cards.research_card({"card": raw}, {"text": "认真喝水。"}, [observation] if visual else None)
    store, policy, day, version = example(tmp_path, monkeypatch, factory=configured, study_card=card)
    asset = approved_image(store)
    catalog = topics.catalog(store)
    chosen = topics.select(store, dict(version=version, brief_id=catalog["brief_id"], candidate_index=0,
                          creative_stamp=catalog["creative_stamp"], creative={"observation": "前爪并拢",
                          "asset_id": asset, "confirmed": True}))
    calls = []

    def respond(owner, rules, date, instruction, data):
        stage = data.get("writing_stage", "review")
        calls.append(stage)
        topic = data.get("content", data)["selected_topic"]
        assert topic["creative_brief"]["focus"] == "前爪并拢"
        assert topic["creative_brief"]["rhythm"] == "一句停住"
        assert topic["creative_brief"].get("image_role") == (role if visual else None)
        assert "蓝色水壶" not in str(topic)
        if stage == "writing_draft":
            return draft("你家一天喝多少水？")
        if stage == "writing_revision":
            assert "Skill Runtime" not in str(data["sources"])
            return dict(draft("小手放得挺规矩。"), title="喝水也站军姿")
        ok = "规矩" in data["content"]["body"]
        return {"pass": True, "reason": "格式通过", "issues": [], "creative_check": {
            "intent_ok": ok, "focus_ok": ok, "materials_ok": True, "original_ok": True,
            "reason": "与原卡一致" if ok else "把画面笑点写成提问", "suggestion": "去掉提问"}}

    mock_content_model(monkeypatch, respond)
    result = content.produce_content(store, policy, day, version)
    assert calls == ["writing_draft", "review", "writing_revision", "review"]
    assert result["ready"] and result["revision_count"] == 1
    saved = store.objects("content")[0]
    assert saved["quality"]["creative_check"]["revision"] == chosen["creative_brief"]["revision"]
    assert saved["asset_ids"] == [asset] and saved["require_operator_release"]
    details = content_library.detail(store, saved["id"])
    assert details["content"]["creative_previous"]["body"] == "你家一天喝多少水？"
    assert not store.objects("content_release")
    assert content.produce_content(store, policy, day, version)["writing_state"] == "reused"
    assert len(calls) == 4


def test_research_selection_respects_scope_and_expires_at_day_change(tmp_path, monkeypatch):
    from plugins.operations import creative_profile, policy as policies
    store, policy, _, _ = example(tmp_path, monkeypatch)
    prefs = writing_preferences.catalog(store, "xiaohongshu")
    body = dict(platform="xiaohongshu", action="creative_reference", choice="prefer", stamp=prefs["stamp"])
    with pytest.raises(ValueError, match="不可用"):
        writing_preferences.update(store, dict(body, source_id="missing"))
    saved = writing_preferences.update(store, dict(body, source_id="source"))
    assert saved["preferred_source"] == "source"
    assert creative_profile.read(store, policy)["preferred"] == "source"
    monkeypatch.setattr(policies, "local_day", lambda _: "2099-01-02")
    assert not creative_profile.read(store, policy)["preferred"]


def test_generated_cover_is_reusable_but_unselected_photos_never_reach_the_writer(tmp_path, monkeypatch):
    from tests.plugins.operations_support import mock_content_model
    from tests.plugins.test_operations_content_autorepair import configured

    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充", factory=configured)
    unrelated = approved_image(store, "不属于这篇的实拍.png")
    calls = []

    def respond(owner, rules, date, instruction, data):
        stage = data.get("writing_stage", "review")
        calls.append(stage)
        if stage == "writing_draft":
            assert data["assets"] == []
            return dict(draft("小手放得挺规矩。"), title="喝水也站军姿")
        assert unrelated not in {item["id"] for item in data["assets"]}
        return {"pass": True, "reason": "已核实", "issues": [], "creative_check": {
            "intent_ok": True, "focus_ok": True, "materials_ok": True, "original_ok": True, "reason": "方向一致"}}

    mock_content_model(monkeypatch, respond)
    first = content.produce_content(store, policy, day, version)
    saved = store.objects("content")[0]
    assert first["ready"] and saved["asset_ids"] and unrelated not in saved["asset_ids"]
    repeated = content.produce_content(store, policy, day, version)
    assert repeated["content_id"] == first["content_id"] and repeated["writing_state"] == "reused"
    assert calls == ["writing_draft", "review"]
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (saved["asset_ids"][0],))
    with pytest.raises(ValueError, match="素材"):
        content.produce_content(store, policy, day, version)
    assert len(calls) == 2


def test_no_creative_fallback_after_opt_out_and_no_old_client_lock(tmp_path, monkeypatch):
    from plugins.operations import topic_recovery
    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充")
    catalog = topics.catalog(store)
    with pytest.raises(ValueError, match="刷新"):
        topics.select(store, dict(version=version, brief_id=catalog["brief_id"], candidate_index=0))
    configure(store, "legacy")
    assert not topics.catalog(store)["candidates"]
    assert topic_recovery.recover(store, policy, day, version, TimeoutError()) is None


def test_peer_copy_is_rejected_even_when_model_accepts_and_unknown_visual_stays_unverified(tmp_path, monkeypatch):
    from plugins.operations import creative_cards, creative_writing
    store, policy, day, _ = example(tmp_path, monkeypatch, need="无需补充")
    topic = topics.production_topic(store, policy, day)
    article = dict(draft("喝水时候双手并拢，尾巴也像尺子一样伸得笔直。"), selected_topic=topic)
    result = {"pass": True, "creative_check": dict(intent_ok=True, focus_ok=True, materials_ok=True,
                                                    original_ok=True, reason="符合")}
    creative_writing.review(article, result, [{"id": "source", "text": article["body"].replace("，", "")}])
    assert not result["pass"] and "主参考" in result["creative_check"]["reason"]
    row = creative_cards.research_card({"card": {"need": "记录", "image_role": "图作说明", "rhythm": "三段式"}},
                                      {"text": "#睡相 #小豆丁"})
    assert row["tags_only"] and row["need"] == "实拍" and row["visual"] == "未核验"
    assert not row["image_role"] and not row["rhythm"]


def test_preview_and_training_use_the_same_edits_except_for_independent_exam(tmp_path, monkeypatch):
    from plugins.operations import model, writing_learning
    from plugins.operations.training import coach
    store, policy, _, _ = example(tmp_path, monkeypatch)
    current = writing_preferences.catalog(store, "xiaohongshu")
    pair = dict(scene="趣事分享", before="相信大家", after="你瞧")
    prefs = writing_preferences.update(store, dict(platform="xiaohongshu", stamp=current["stamp"],
                                                   action="creative_edit", **pair))
    calls = []

    def preview(owner, rules, day, instruction, data, **kwargs):
        calls.append(data["writing_skill"])
        return {"title": "喝水也站军姿", "body": "你瞧。"}

    monkeypatch.setattr(model, "generate", preview)
    writing_learning.generate(store, dict(platform="xiaohongshu", stamp=prefs["stamp"], mode="preview",
                              values=dict(prefs["values"], scene="趣事分享"), seed="喝水"))
    job = dict(seed="喝水", scene="趣事分享", links={}, mode="自由试写", focus="", count=1)
    with store.connection() as db:
        current = writing_preferences.read(store, db, policy, "xiaohongshu")
        for mode in ("自由试写", "独立考试"):
            context = coach.prompt(db, store, {"sessions": [], "manual": []}, current, policy, "xiaohongshu",
                                   {**job, "mode": mode}, {})
            calls.append(context["writing_skill"])
    assert calls[0]["edit_pairs"] == calls[1]["edit_pairs"] == [pair]
    assert calls[0]["表达任务"] == calls[1]["表达任务"]
    assert "examples" not in calls[2] and "edit_pairs" not in calls[2]


def test_zero_share_and_manual_selection_do_not_grant_automatic_permission(tmp_path, monkeypatch):
    from plugins.operations import creative_profile
    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充")
    configure(store, ratios={**creative_profile.MIX, "日常记录": 55, "趣事分享": 0})
    topics.generate_topics(store, policy, day, version)
    catalog = topics.catalog(store)
    assert catalog["candidates"][0]["manual_only"]
    with pytest.raises(StageSkipped, match="手动"):
        topics.production_topic(store, policy, day)
    topics.select(store, dict(version=version, brief_id=catalog["brief_id"], candidate_index=0,
                  creative_stamp=catalog["creative_stamp"], creative={"title": "只选这一次", "limit": 40}))
    selected = topics.production_topic(store, policy, day)
    assert selected["title"] == "只选这一次" and selected["creative_brief"]["limit"] == 40
    assert creative_profile.read(store, policy)["limit"] == 0


def test_interrupted_batch_never_silently_applies_a_later_selection(tmp_path, monkeypatch):
    from plugins.operations import resume_artifacts
    store, policy, day, version = example(tmp_path, monkeypatch, need="无需补充")
    catalog = topics.catalog(store)
    request = dict(version=version, brief_id=catalog["brief_id"], candidate_index=0, creative_stamp=catalog["creative_stamp"])
    topics.select(store, dict(request, creative={"title": "原选题", "focus": "第一次选择"}))
    with store.connection() as db:
        store.resume_artifacts = resume_artifacts.capture(store, db, day, policy)
    assert topics.production_topic(store, policy, day)["creative_brief"]["focus"] == "第一次选择"
    topics.select(store, dict(request, creative={"title": "另一个选题", "focus": "不应用到原批次"}))
    with pytest.raises(ValueError, match="选题已变化"):
        topics.production_topic(store, policy, day)
    configure(store, "legacy")
    with pytest.raises(ValueError, match="创作策略已变化"):
        topics.production_topic(store, policy, day)


def test_same_proposals_are_grouped_by_material_and_intent_before_scoring():
    from plugins.operations import creative_cards, creative_profile

    evidence, suggestions = [], []
    for index, (scene, need) in enumerate([("趣事分享", "实拍"), ("日常记录", "记录"), ("互动求助", "无需补充")]):
        key = str(index)
        study = dict(scene=scene, focus=f"细节{key}", need=need, intent=scene)
        evidence.append({"id": key, "title": f"参考{key}", "peer_study": {"card": study}})
        for variant in range(2):
            suggestions.append(dict(title=f"候选{key}-{variant}", source_ids=[key], scene="互动求助",
                                    scores=dict(fit=25, novelty=20, value=30, material=25-index, pain=25-index,
                                                discovery=15, sharing=15)))
    brief = {"source_ids": ["0", "1", "2"], "result": {"topics": suggestions}}
    legacy = topics.candidates(brief, published=[])
    strategy = dict(mode="peer", stamp="trial", preferred="", ignored=[], scene="自动判断",
                    ratios=creative_profile.MIX, limit=0)
    rows = topics.candidates(brief, published=[], creating=True)
    current = creative_cards.ranked(rows, evidence, strategy, [], [])
    assert len(legacy) == 6 and legacy[0]["source_ids"] == ["0"]
    assert len(current) == 3 and current[0]["source_ids"] == ["2"]
    assert sum(bool(row["creative_brief"]["missing"]) for row in current) == 2
    assert {row["creative_brief"]["scene"] for row in current} == {"趣事分享", "日常记录", "互动求助"}


def test_account_change_hides_private_materials_and_rejects_old_card_release(tmp_path, monkeypatch):
    from plugins.operations import creative_cards

    store, policy, day, version = example(tmp_path, monkeypatch, need="记录")
    catalog = topics.catalog(store)
    selected = topics.select(store, dict(version=version, brief_id=catalog["brief_id"], candidate_index=0,
                             creative_stamp=catalog["creative_stamp"], creative=dict(confirmed=True, observation="自己核实的细节")))
    manuscript = dict(draft(), selected_topic=selected)
    store.configure(dict(policy, account_id="another-account"), version)
    new_policy = store.policy()[1]
    assert not topics.catalog(store, new_policy, day)["selected"]
    with store.connection() as db:
        with pytest.raises(ValueError, match="账号"):
            creative_cards.check_release(store, db, new_policy, manuscript)
        creative_cards.visible_record(store, db, new_policy, manuscript, selected["creative_brief"])
    assert "creative_brief" not in manuscript["selected_topic"]
    assert "账号" in manuscript["creative_unavailable"]


def test_authorized_peer_read_to_topic_with_no_visual_egress(tmp_path, monkeypatch):
    from plugins.operations import daily_tasks, model, organization_catalog, peer_study, workflow, workspace_broker
    from plugins.operations.policy import local_day
    from tests.plugins.test_operations_peer_study import configured

    store = configured(tmp_path)
    version, policy = store.policy()
    day = local_day(policy)
    initial = writing_preferences.catalog(store, "xiaohongshu")
    assert initial["suggest_peer"] and initial["creation"]["mode"] == "legacy"
    assert topics.catalog(store)["creative_stamp"] is None
    configure(store, study_images=True, vision=False)
    assert not writing_preferences.catalog(store, "xiaohongshu")["suggest_peer"]
    assert topics.catalog(store)["study_enabled"] is True
    stage, slot = next(daily_tasks.internal_slots(store, policy, day))
    run = store.start_run(day, stage, slot, version)
    note = "a" * 24
    url = "https://www.xiaohongshu.com/search_result/" + note + "?xsec_token=sample"

    def browser(owner, kind, payload):
        key = owner.enqueue(kind, payload)
        command = workspace_broker.poll(store.workspace, store.scope["account"], "web", False, read_protocol=2)["command"]
        if payload["operation"] == "search":
            output = dict(urls=[url], samples=[dict(id=note, likes="100")],
                          observation=dict(platform="xiaohongshu", intent="content.search", ids=[note]))
        else:
            assert command["payload"]["study_images"]
            output = dict(url=url, title="小手背起来", text="喝水挺认真。", peer_images=["https://img.xhscdn.com/demo"])
        owner.acknowledge(key, "web", dict(output, ready=True, account_id="me"), read_attempt=command["read_attempt"])
        return owner.command(key)["result"]

    def study(owner, rules, today, instruction, data):
        assert "xhscdn.com" not in str(data)
        return {"items": [dict(source_id=data["sources"][0]["id"], category="案例经验", relevant=True,
                               summary="喝水姿势", facts=["喝水挺认真。"], opinions=[], uncertainties=[], keywords=["荷兰猪"],
                               technique="郑重语气", angle="动作反差",
                               card=dict(scene="趣事分享", need="实拍", intent="看姿势", focus="前爪", avoid="参数"))]}

    monkeypatch.setattr(workflow, "browser", browser)
    monkeypatch.setattr(model, "generate", study)
    result = peer_study.study_peers(store, policy, day, version)
    store.finish_run(run, "completed", result)
    entry = organization_catalog.catalog(store, category="运营研究")["items"][0]
    assert entry["peer_study"]["card"]["visual"] == "未核验"
    assert "xhscdn" not in str(entry) and "xsec_token" not in str(entry)
    prefs = writing_preferences.catalog(store, "xiaohongshu")
    writing_preferences.update(store, dict(platform="xiaohongshu", action="creative_reference",
                               choice="prefer", stamp=prefs["stamp"], source_id=entry["source_id"]))
    monkeypatch.setattr(topics, "generate", lambda *args: {"topics": [
        dict(title="姿势标准", source_ids=[entry["source_id"]], scene="互动求助")]})
    topics.generate_topics(store, policy, day, version)
    card = topics.catalog(store)["candidates"][0]["creative_brief"]
    assert card["scene"] == "趣事分享" and card["missing"] and card["primary_id"] == entry["source_id"]


def test_training_confirmed_edits_are_shared_with_preferences_but_hidden_during_exam(tmp_path, monkeypatch):
    from plugins.operations import creative_writing, model
    from plugins.operations.training import application, service
    from plugins.operations.writing_drafts import DraftConflict
    from tests.plugins.test_operations_training import act, request
    store, policy, day, _ = example(tmp_path, monkeypatch, need="无需补充")
    old_topic = topics.production_topic(store, policy, day)
    pair = dict(scene="趣事分享", before="美好的一天", after="被挤到角落了")
    negative = dict(scene="趣事分享", before="建议收藏", after="", avoid_only=True)
    first = request(store, "creative_edit", **pair)
    stale = request(store, "creative_edit", **negative)
    assert service.mutate(store, first)["creative_edits"] == [pair]
    assert service.mutate(store, first)["creative_edits"] == [pair]
    with pytest.raises(DraftConflict):
        service.mutate(store, stale)
    assert act(store, "creative_edit", **negative)["creative_edits"] == [negative, pair]
    prefs = writing_preferences.catalog(store, "xiaohongshu")
    assert prefs["creative_edits"] == [negative, pair]
    assert topics.catalog(store)["creative_stale"]
    with store.connection() as db:
        current = writing_preferences.read(store, db, policy, "xiaohongshu")
    from plugins.operations.creative_profile import strategy
    skill, _ = creative_writing.style_inputs({}, [], {}, strategy(current), old_topic["creative_brief"])
    report = application.receipt(skill)
    assert report["edits"] == [pair] and report["avoided"] == ["建议收藏"]
    calls = []

    def generate(owner, rules, today, instruction, data, **kwargs):
        calls.append(data["writing_skill"])
        return dict(summary="保持口吻", signals=[], versions=[dict(title="时间", body="刚出门。")])

    monkeypatch.setattr(model, "generate", generate)
    act(store, "generate", mode="独立考试", scene="趣事分享")
    assert "edit_pairs" not in calls[0] and "不要使用的表达" not in calls[0]
    act(store, "creative_edit", remove=True, **negative)
    assert writing_preferences.catalog(store, "xiaohongshu")["creative_edits"] == [pair]


def test_example_mode_skips_before_model_and_rechecks_withdrawn_example(tmp_path, monkeypatch):
    from tests.plugins.test_operations_training import act
    from plugins.operations import creative_cards
    store, policy, day = setup(tmp_path, monkeypatch)
    configure(store, "example")
    calls = []

    def plan(owner, rules, today, instruction, data, **options):
        calls.append(data["creation"]["example_scenes"])
        return {"topics": [dict(title=title, scene=scene, need="无需补充", source_ids=["source"],
                                sharing=dict(decision="可写", detail="同一只小猫的不同站姿", reason="能看出姿势的反差"))
                           for title, scene in [("缺范文的选题", "日常记录"), ("能写的选题", "趣事分享")]]}

    monkeypatch.setattr(topics, "generate", plan)
    with pytest.raises(StageSkipped, match="范文库"):
        topics.generate_topics(store, policy, day, 1)
    assert not calls
    page = act(store, "library_add", entries=[dict(scene="趣事分享", title="阳台日记", body="种的是葱，长出了蒜。")])
    topics.generate_topics(store, policy, day, 1)
    assert calls == [["趣事分享"]]
    chosen = topics.production_topic(store, policy, day)
    assert chosen["title"] == "能写的选题"
    assert "范文" in topics.catalog(store)["candidates"][1]["creative_brief"]["missing"]
    act(store, "library_toggle", example_id=page["library"][0]["id"])
    assert not topics.catalog(store)["candidates"]
    with pytest.raises(StageSkipped, match="已变化"):
        creative_cards.require(store, policy, chosen, [])

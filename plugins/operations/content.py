"""Content production and quality checks, independent of external publishing."""
from contextlib import closing
import hashlib
import json
from .review_quality import generate
from .policy import now_iso
from .organization import production_evidence
from .outcomes import StageSkipped
from . import creative_cards, creative_writing, model_inputs as inputs, writing_preferences
from .store import encoded
from .planning.session import PlanningSession, PlanningTools


def content_digest(content):
    return hashlib.sha256(json.dumps([content["title"], content["body"]], ensure_ascii=False).encode()).hexdigest()


def validate_content(content, sources, assets, *, require_assets=False):
    # if not isinstance(content.get("title"), str) or not isinstance(content.get("body"), str) or not 0 < len(content["title"]) <= 20 or not 0 < len(content["body"]) <= 900:
    #     raise ValueError("内容长度或格式不符合要求")
    source_ids = content.get('source_ids')
    from .writing_origin import original
    if not isinstance(source_ids, list) or (not source_ids and not original(content)) or any(not isinstance(identity, str) for identity in source_ids) or not set(source_ids) <= {s["id"] for s in sources}:
        raise ValueError("内容引用来源不匹配")
    ids = content.get("asset_ids", [])
    if not isinstance(ids, list) or not set(ids) <= {a["id"] for a in assets}:
        raise ValueError("内容引用素材不匹配")
    if require_assets and not ids:
        raise ValueError("缺少获授权图片，请完善内容版本后发布")


def check_content(store, policy, day, version, content, sources, *, retry_origin=None):
    from .industry import check_public_context
    check_public_context(store, content, policy, day)
    digest = content_digest(content)
    history = public_history(store, policy, day)
    assets = [a for a in store.objects("asset") if a["id"] in content.get("asset_ids", [])]
    from .content_evidence import review_sources
    from .retained_citations import review_inputs
    sources = review_inputs(store, policy, content, sources)
    instruction = (
        '核对文本是否符合主题、受众、风格，事实是否有来源，是否复制原文或编造经历，是否重复提供的历史内容。'
        '按 writing_skill 中明确选择的口吻、篇幅和标题偏好评估，用户明确要求的教程或长文可以展开。偏好不能改变事实和授权标准。'
        '日常分享可以只有一句配文或一个细节。按表达是否自然清楚评价结构，不因篇幅短、没有教程步骤、总结或互动提问而扣分或要求扩写。'
        '区分主观感受和可核实的亲历，不得将参考资料中他人的经历冒充作者亲历。'
        'history只包含实际已发布文章，未发布草稿与本稿修改版本不构成重复发布；仅话题相同不算重复。'
        'assets 是素材元数据，只核对引用与授权，不宣称已看过图片或完成视觉一致性检查。'
        'generated_typography=true表示系统制作的标题文字封面，不是现场照片；不要求正文声明封面引用关系，不另加此类阻断条件。'
        '日期严格区分：day/collected_at是采集时间，不是原文发布时间；分析窗口不是来源发布日期范围。'
        'history.day是内容生成日期，publication_recorded_at是提交记录时间，不代表平台发布时间。'
        '返回 {"pass":true或false,"reason":"具体依据","issues":[{"code":"unsupported_fact/date_scope/duplicate/asset/other",'
        '"quote":"稿件中有问题的原句","source_ids":[],"message":"原因","suggestion":"具体修改建议"}]}。通过时issues为空。'
        '不确定时pass为false；这是自动检查，不是人工审核。source_truncated表示抓取缺失，excerpted表示本轮节选；'
        '不能把未提供的原文当作已经核对或断言原文没有相关内容，证据不足时指出具体需补证的句子。')
    from .review_scores import instruction as score_instruction
    instruction += score_instruction('text')
    if creative_writing.card_of(content):
        instruction += creative_writing.REVIEW
    if any(asset.get('cover_spec') for asset in assets):
        instruction += 'cover_spec是实际绘制的封面文案，也应核对是否含有无依据的数字、承诺或实测说法；不评价图片视觉质量。'
    if any(asset.get('visual_page') for asset in assets):
        instruction += 'visual_page是实际组图的所有可见文案，同样逐条核对事实、范围和来源；AI插画为概念示意，不是实拍或真实界面。'
    visual = None
    if any(asset.get('generated_magazine') for asset in assets):
        from .visual_review import for_assets
        visual = for_assets(store, content.get('asset_ids', []))
    previous = (content.get('previous_issues') or {}).get('text')
    if previous:
        instruction += ('previous_issues 是旧稿问题，仅作复核线索。逐项对照当前稿和来源，在 reason 中按序简述解决情况，'
                        '仅将仍存在的问题和新增问题列入 issues。')
    data = inputs.checked(store, 'content_check', {"writing_skill": writing_preferences.instructions(content.get('writing_skill')),
         **({'previous_issues': previous} if previous else {}),
         "policy": inputs.policy(policy),
         "content": {**inputs.fields(content, ('id', 'title', 'body', 'source_ids', 'asset_ids')), 'selected_topic': inputs.selected_topic(content.get('selected_topic'))},
         "sources": review_sources(content, sources), "assets": inputs.assets(assets), "history": inputs.history(history),
         **({"visual_review": visual} if visual else {})})
    from .editorial import overlap
    from .operating_goals import context
    from .fact_checks import claims
    checks = claims(content, data['sources'])
    if checks:
        data['claim_checks'] = checks
        instruction += ('claim_checks 仅为待核对原句及候选片段，不是结论。对照全部引用逐条验证数字、限定条件和可能性。'
                        '不能将个案推为普遍结论，将可能写成必然。无依据的问题必须指出原句和来源编号。')
    data['similar_paragraphs']=overlap(content['body'],history)
    data['objectives']=context(store,day)
    instruction+='对照相似段落指出重复结论与不同读者场景的改写方向。系列背景相同不能单独判为重复。逐条核对价格限定、日期、时效和承诺依据，一次列全所有须修改的问题。'
    from .model_fingerprint import fingerprint as route_digest
    lineage = {'model':route_digest('text'),'instruction': instruction, 'data': data, 'version': version}
    if card := creative_writing.card_of(content):
        from .creative_claims import VERSION
        lineage["creative_revision"] = (card["revision"], VERSION)
    signature = hashlib.sha256(encoded(lineage).encode()).hexdigest()
    cached = next((row for row in store.objects('check', day) if row.get('input_signature') == signature and row['result'].get('pass') is True), None)
    from .review_policy import get as review_settings
    from .review_scores import score
    if cached and (review_settings(store)['mode'] != 'score' or score(cached['result'], 'text') is not None):
        store.event('content_check_reused', {'content_id': content.get('id'), 'check_id': cached['id']})
        return cached['result']
    from .writing_output import checked, review_result

    def request(reason):
        if reason is None:
            return generate(store, policy, day, instruction, data)
        from .content_revision import guard
        guard(store, policy, version, retry_origin or content)
        correction = (instruction + ' 上次输出格式无效，请按相同标准重新审核原稿。只输出一个完整 JSON 对象，'
                      'pass 必须为布尔值，issues 必须为数组，评分依据简明，检查所有引号和括号均已闭合。')
        return generate(store, policy, day, correction, data)

    result = checked(store, policy, day, 'content_check', request, review_result,
                     allow_retry=not (content.get('automatic_review') or {}).get('retry_pending'))
    creative_writing.review(content, result, sources)
    issues = result.get('issues', [])
    result.update(scope="text_and_asset_metadata", visual_review="not_performed")
    if visual:
        result['visual_review'] = visual
        if visual.get('pass') is not True and not visual.get('technical'):
            result['pass'] = False
            result['reason'] = visual.get('reason') or '组图视觉检查未通过'
            result['issues'] = [*issues, {'code': 'visual', 'message': result['reason']}]

    store.put("check", {"day": day, "content_id": content.get("id", digest), "version": version, "automatic": True, "input_signature": signature, "result": result})
    return result


def produce_content(store, policy, day, version):
    # One live manuscript owns its history. A retry restores only validated checkpoints.
    with closing(PlanningSession(PlanningTools(store, policy, day, "content"))) as session:
        return _produce_content(store, policy, day, version, session)


def _produce_content(store, policy, day, version, session):
    from .review_policy import get as review_settings
    review_revision = review_settings(store)['revision']
    from .topics import production_topic
    from .industry import production_context, preferred_sources
    analysis = production_context(store, policy, day)
    topic = production_topic(store, policy, day)
    preferred = topic.get('source_ids', []) if topic else preferred_sources(analysis)
    sources, evidence = production_evidence(store, policy, day, preferred)
    if topic and topic.get("source_ids"):
        sources = [source for source in sources if source["id"] in topic["source_ids"]]
        evidence = [row for row in evidence if row['id'] in topic['source_ids']]
        if set(topic["source_ids"]) != {row["id"] for row in evidence}:
            raise StageSkipped("已选题目的来源资料不可用，请核对资料或重新选题")
    if not sources:
        raise StageSkipped("缺少可追溯来源，暂不生成内容")
    source_evidence = evidence
    strategy = creative_cards.require(store, policy, topic, evidence)
    card = (topic or {}).get("creative_brief")
    evidence = inputs.evidence(evidence, topic.get('source_ids', []) if topic else ())
    included = {row['id'] for row in evidence}
    sources = [row for row in sources if row['id'] in included]
    approved_assets = [a for a in store.objects("asset") if a.get("authorized") and not a.get("revoked")]
    assets = approved_assets
    from .content_recovery import fingerprint, pending
    subject = getattr(store, 'plan_instruction', '') or (topic or {}).get('title') or policy['topic']
    from .training import application
    from .writing_style import AUTO, choose
    skill, references, scores, training = writing_preferences.formal_inputs(store, policy, subject)
    excluded = []
    if strategy:
        skill, excluded = creative_writing.style_inputs(skill, references, training, strategy, card)
        evidence = creative_writing.inspiration(evidence, card)
        assets = [asset for asset in assets if asset["id"] == card["asset_id"]]
        scores = [score for score in scores if score.get("场景") == card["scene"]]
    guidance = writing_preferences.instructions(skill)
    if not strategy:
        application.apply(guidance, training, AUTO if skill.get('automatic_scene') else skill['scene'])
    if guidance.get('automatic_scene'):
        # Select the two excerpts after planning, when the actual genre is known.
        guidance.pop('examples', None)
    data = inputs.checked(store, 'content', {"writing_skill": guidance,
         **({"article_scores": scores} if scores else {}),
         "analysis": inputs.analysis(analysis, evidence), "policy": inputs.policy(policy), "sources": evidence,
         "assets": inputs.assets([asset for asset in assets if not any(asset.get(key) for key in ('generated_typography', 'generated_magazine', 'generated_visual_art', 'designer_background', 'designer_cover'))]), "tasks": inputs.tasks(store.objects("task", day)),
         "image_mode": policy.get("image_mode", "magazine"), "selected_topic": inputs.selected_topic(topic), "recent_content": inputs.history(public_history(store, policy, day)), "performance_review": []})
    from . import content_writer
    from .automatic_review import finish_production
    from .operator_evidence import grounded_input
    data = grounded_input(store, policy, day, data, sources=creative_writing.inspiration(sources, card), platform='xiaohongshu')
    if card:
        data["creative_revision"] = card["revision"]
        data["creative_instruction"] = creative_writing.directions(card)
    from .model_fingerprint import fingerprint as route_digest
    from .operator_memory import identity as style_id
    base = fingerprint({**data, 'writing_scope': skill['scope'], 'reference_set': style_id(references, training),
                        'model_route': route_digest('text')}, version, analysis)
    signature = content_writer.variant_key(store, base)
    draft = pending(store, day, signature)
    mode = getattr(store, 'draft_mode', 'reuse')
    if draft:
        validate_content(draft, sources, approved_assets)
        store.event('content_reused', {'content_id': draft['id'], 'source_ids': draft['source_ids'], 'revision_index': draft.get('revision_index', 0)})
        store.progress('复用已保存图文，继续尚未完成的检查或修订', {'content_id': draft['id']})
        return {**finish_production(store, policy, day, version, draft, sources, session), 'writing_state': 'reused', 'draft_mode': mode}
    prior = pending(store, day, base) if signature != base else None
    from .fact_checks import lessons
    corrections = lessons(store, skill.get('scope'))
    if corrections:
        data['verified_corrections'] = corrections
    content, writing_state, outline_id = content_writer.write(
        store, policy, day, version, analysis, data, sources, signature, prior, session, references, training,
        creative_topic=topic if card else None)
    report = content.pop('training_application')
    if card:
        report["excluded"] = excluded
        creative_writing.bind(content, card)
    from .editorial import overlap
    content["overlap_notes"]=overlap(content["body"],data.get("recent_content",[]))
    scene = content.pop('writing_scene', None)
    if skill.get('automatic_scene') and scene:
        skill = choose({**skill, 'scene': AUTO}, subject, scene)
    if scores:
        skill.update(rating_lesson=content.pop("rating_lesson", ""), rating_count=len(scores))
    if report["rules"]:
        skill["training_rules"] = report["rules"]
    # Keep the frozen style, not text copied from another work.
    content["writing_skill"] = {k: v for k, v in skill.items() if k not in (
        'examples', 'automatic_scene', 'training_feedback', 'confirmed_background', 'edit_pairs', 'persona', '不要使用的表达')}
    content["analysis_context"] = analysis
    content["selected_topic"] = topic
    if production_topic(store, policy, day) != topic:
        raise StageSkipped('写稿期间选题已变化，请按当前选题重新生成')
    current_sources, current_evidence = production_evidence(store, policy, day, preferred)
    creative_cards.require(store, policy, topic, current_evidence)
    current_ids = {row['id']: row['organization_id'] for row in current_evidence}
    if any(current_ids.get(row['id']) != row['organization_id'] for row in evidence if row['id'] in content['source_ids']):
        raise StageSkipped('写稿期间引用资料已变化，请按最新资料重新生成')
    validate_content(content, current_sources, [a for a in store.objects('asset') if a.get('authorized') and not a.get('revoked')])
    content['visual_required'] = not content['asset_ids'] and policy.get('image_mode', 'magazine') == 'magazine'
    content['designer_required'] = True
    if content['asset_ids']:
        content['cover_origin'] = 'article_image'
    if card and card["asset_id"]:
        content.update(cover_origin="user_selected", designer_required=False)
    cited = [row for row in source_evidence if row['id'] in content['source_ids']]
    content['organization_ids'] = [row['organization_id'] for row in cited]
    content['organized_evidence'] = cited
    draft = {**content, "day": day, "version": version, "ready": False, "review_pending": True,
             "production_input": signature, "writing_outline_id": outline_id, "draft_mode":mode, "state": "needs_review", "created": now_iso(),
             "quality": {"pass": False, "reason": "草稿已保存，等待自动质量检查"},
             **({'debug_id': store.debug_id} if getattr(store, 'debug_id', None) else {})}
    draft['review_policy_revision'] = review_revision
    if getattr(store, 'daily_writing', False):
        from .daily_tasks import manuscripts
        completed, _ = manuscripts(store, day)
        if len(completed) >= policy['draft_goal']:
            raise StageSkipped('今日新稿目标已完成')
    application.save(store, signature, skill["scope"], report)
    draft['id'] = store.put('content', draft)
    return {**finish_production(store, policy, day, version, draft, sources, session), 'writing_state': writing_state, 'draft_mode': mode}


def public_history(store, policy, day):
    from .content_history import published
    return published(store, policy, day)

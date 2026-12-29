"""Bind plugin design decisions and revision-specific candidates to operations budgets."""
import hashlib
import logging
from types import SimpleNamespace

from . import designer_jobs as jobs, designer_render as engine
from .model_errors import CoverPluginError, ModelOutputError, TECHNICAL_ERRORS
from .policy import local_day, now_iso
from .store import encoded


def check_current(store, job):
    from .batch_cancellation import check
    from .workspace_execution import check_running
    check(store)
    if job['automatic']:
        check_running(store)
    with store.connection() as db:
        return jobs.current(db, job)


def model_step(store, job, phase, brief, image=None):
    from agent.token_ledger import bind
    from agent.token_tracking import close_task
    from .model import reserve_call
    from .model_budget_ledger import settle
    from .model_budget_recovery import attach
    from .usage_context import begin
    policy = store.policy()[1]
    day = local_day(policy)
    budget = reserve_call(store, policy, day, manual=not job['automatic'], role="cover")
    context = response = None
    state = 'failed'
    try:
        # A separate task per reservation keeps concurrent cover receipts disjoint.
        context = begin(store, store.current_run_id or budget, task_id=budget)
        attach(store, budget, context, 0)
        with bind(context, include_agent_turns=True), engine.exchange({'phase': phase, 'brief': brief}, image) as (_, result):
            response = SimpleNamespace(usage=result.get('usage'))
        state = 'completed'
        return result
    finally:
        close_task(context, state)
        settle(store, budget, response, context, 0)
        usage=getattr(response,"usage",None)
        receipt=usage if isinstance(usage,dict) else {}
        from .model_budget_ledger import known_tokens
        total=known_tokens(usage)
        store.event("cover_usage",{"budget_id":budget,"manuscript":job.get("origin_id"),"lane":"vision" if image else "text",
                     "tokens":{"total_tokens":total},"cost":receipt.get("cost"),"currency":receipt.get("currency")})


def previous_previews(store, job):
    if not job.get('quick_preview'):
        return {}
    import json
    with store.connection() as db:
        rows = db.execute(
            "SELECT json_extract(data,'$.asset_id'),json_extract(data,'$.design') FROM objects WHERE kind=? "
            "AND json_extract(data,'$.kind')=? AND json_extract(data,'$.origin_id')=? "
            "AND json_extract(data,'$.revision')=? AND json_extract(data,'$.state')='completed' "
            "AND json_extract(data,'$.design') IS NOT NULL ORDER BY rowid DESC",
            (jobs.KIND, job['kind'], job['origin_id'], job['revision']),
        ).fetchall()
    return {asset: json.loads(design) for asset, design in rows}


def unrelated_images(draft, feedback):
    images = draft.get('asset_ids', [])
    pages = (feedback or {}).get('unrelated_pages') or []
    return {images[p - 1] for p in pages if type(p) is int and 1 <= p <= len(images)}


def article_images(draft, feedback=None):
    images = draft.get('asset_ids', [])
    body = images if draft.get('cover_origin') == 'article_image' else images[1:]
    excluded = unrelated_images(draft, feedback)
    return [key for key in body if key not in excluded]


def design_cover(store, job):
    from .template_fallback import no_image_model
    from .writing_document import project
    draft = check_current(store, job)
    policy = store.policy()[1]
    manuscript = project(draft['document']) if job['kind'] == 'writing' else draft
    body = manuscript['body']
    unrelated = unrelated_images(manuscript, job.get('feedback'))
    ordered = [key for key in manuscript.get('asset_ids', []) if key not in unrelated]
    referenced = set(ordered)
    if draft.get('cover_asset_id'):
        referenced.add(draft['cover_asset_id'])
    from .model_inputs import assets
    existing = assets([a for a in store.objects('asset') if a['id'] in referenced and a.get('authorized') and not a.get('revoked')]) if referenced else []
    brief = {'existing_images': existing[:18], **job['spec'], 'body': job.get('excerpt') or body[:6000], 'audience': policy.get('audience'), 'channel': '小红书',
             'has_background': bool(job.get('background')), 'image_model': not no_image_model() and not (job['automatic'] and policy.get('image_mode') == 'basic')}
    if job['automatic'] and job['kind'] == 'content':
        from .cover_lists import headings, discouraged
        brief['discouraged_templates'] = discouraged(store, (draft.get('writing_skill') or {}).get('scope'))
        brief['list_items'] = headings(brief['title'], job.get('excerpt') or body)
        brief['list_rule'] = '完整清单须逐项绘制。版式容量不足时仅使用原题，不生成不完整的清单。'
    available = {a['id'] for a in existing}
    originals = {a['id'] for a in existing if not any(a.get(key) for key in
                 ('generated_typography', 'designer_cover', 'generated_magazine'))}
    reference = (job.get('background') or next((key for key in ordered if key in originals), None)
                 or next((key for key in [draft.get('cover_asset_id'), *ordered] if key in available), None))
    from .operating_goals import context
    brief['visual_identity']=context(store,local_day(policy))
    brief['topic'] = policy.get('topic', '')
    visual = (draft.get('writing_skill') or {}).get('visual')
    if visual and visual != '跟随计划':
        brief['visual_preference'] = visual
    from .operator_memory import retrieve
    preferences = retrieve(store,local_day(policy), '封面 '+brief['topic'], platform='xiaohongshu')
    if preferences:
        brief['business_experience'] = preferences
    body_images = article_images(draft, job.get('feedback')) if job['automatic'] and job['kind'] == 'content' else []
    previous = previous_previews(store, job)
    excluded = set(previous) | unrelated
    if job.get('feedback'):
        brief['review'] = job['feedback']
        if draft.get('asset_ids') and draft.get('cover_origin') == 'designer':
            excluded.add(draft['asset_ids'][0])
    if job.get('quick_preview') and ordered:
        excluded.add(ordered[0])
    if previous:
        brief['avoid_designs'] = list(previous.values())[:20]
    run_rounds(store, job, brief, reference, body_images, excluded)


def title_design(title, previous=()):
    layouts = (('soft', 'frame', 'pink'), ('print', 'collage', 'blue'),
               ('handwriting', 'highlighter', 'mint'))
    used = {(item.get('style'), item.get('variant')) for item in previous}
    style, variant, palette = next((row for row in layouts if row[:2] not in used), layouts[0])
    return {'title': title, 'subtitle': '', 'eyebrow': '', 'keywords': [], 'template': 'xiaohongshu',
            'style': style, 'variant': variant, 'size': 'normal', 'palette': palette}


def recover_design(job, error):
    from .cover_assessment import allow_template

    # Installed designers report exceptions through the tool registry's text envelope.
    message = str(error).removeprefix("[TOOL_ERROR] Tool execution failed: ")
    return (job['automatic'] and job['kind'] == 'content' and job.get('feedback')
            and allow_template(job)
            and not job.get('charged') and not job.get('dispatch_pending')
            and message.startswith(('JSONDecodeError:', 'ValueError: 封面设计回复格式无效',
                                    'ValueError: 封面设计未完成，未采用本轮摘要')))


def render_round(store, job, brief, image):
    from .visual_sets import asset_bytes

    try:
        choice = model_step(
            store, job, "design", brief, asset_bytes(store, image) if image else None
        )
    except CoverPluginError as exc:
        if not recover_design(job, exc):
            raise
        check_current(store, job)
        reason = '封面设计未返回有效方案，使用稿件原题排版并复检'
        job.update(design=title_design(brief['title'], brief.get('avoid_designs', ())),
                   panel='bottom', background=None,
                   template_fallback=reason, cover_choice='design_new', choice_reason=reason)
        brief['has_background'] = False
        store.progress(reason)
        return engine.render(store, job), reason
    check_current(store, job)
    if not isinstance(choice, dict) or not isinstance(choice.get("reason"), str) or not choice["reason"].strip():
        raise ModelOutputError("封面设计未返回选择依据")
    if brief["choose_first_image"]:
        # Legacy plugins can only design a new cover. Never infer permission to use the photo.
        decision = choice.get("cover_choice", "design_new")
        if decision not in ("use_first", "design_new"):
            raise ModelOutputError("封面设计返回的首图判断无效")
        job.update(cover_choice=decision, choice_reason=choice["reason"])
        if decision == "use_first":
            job.update(state="completed", asset_id=image, background=None)
            return None
    if not isinstance(choice.get("design"), dict) or not choice["design"] or choice.get("panel") not in ("top", "bottom"):
        raise ModelOutputError("封面设计未返回有效方案")
    if brief["choose_first_image"] and "cover_choice" not in choice and not all(
        isinstance(choice["design"].get(key), str) and choice["design"][key].strip()
        for key in ("title", "template")
    ):
        raise ModelOutputError("封面插件没有首图判断，且新封面方案不完整")
    from .cover_lists import compatible
    renderer = choice.get("renderer_version")
    job["renderer_version"] = renderer
    capacity = 6 if renderer == 6 and choice["design"].get("template") == "checklist" else 3
    if not compatible(choice["design"], capacity):
        if not job["automatic"]:
            raise ValueError("关键词与标题数量或模板容量不符，请更换版式")
        reason = "清单数量与版式不匹配，改用原题封面并核对实图"
        job.update(design=title_design(brief["title"]), panel="bottom", template_fallback=reason)
        return engine.render(store, job), reason
    job.update(design=choice["design"], panel=choice["panel"])
    prompt = choice.get("background_prompt")
    if job["mode"] == "ai" and brief["image_model"] and prompt:
        from .storage_inventory import ensure_capacity
        ensure_capacity(store)
        jobs.reserve_dispatch(store, job)
        job["background"] = engine.generate_background(store, prompt)
        job["dispatch_pending"] = False
        with store.connection() as db:
            jobs.save(db, job)
    return engine.render(store, job), choice["reason"]


def review_round(store, job, brief, asset, reason):
    from .cover_assessment import assess, remember_suggestions
    from .model_fingerprint import fingerprint as digest
    route=digest("vision")
    from .visual_sets import asset_bytes
    from .outcomes import StageSkipped

    check_current(store, job)
    context = {
        "title": brief["title"],
        "subtitle": brief.get("subtitle", ""),
        "body": brief["body"][:1500],
        "business_experience": brief.get("business_experience", []),
        "expected_keywords": job["design"].get("keywords", []),
    }
    from .review_quality import verified_visual

    def request(note):
        check_current(store, job)
        prompt = {**context, "correction": note} if note else context
        response = model_step(store, job, "review", prompt, asset_bytes(store, asset))
        return response.get("review")

    def validate(raw):
        try:
            return assess(raw)
        except ValueError as exc:
            raise ModelOutputError(str(exc)) from exc

    try:
        policy = store.policy()[1]
        review = verified_visual(store, policy, local_day(policy), "cover", request, validate)
    except StageSkipped:
        raise
    except Exception as exc:
        logging.getLogger(__name__).exception(
            "Cover candidate review failed for %s", job["id"]
        )
        review = {
            "pass": None,
            "reason": "视觉检查不可用：" + str(exc),
            "issues": [],
            "decision": "unavailable",
            "technical": isinstance(exc, TECHNICAL_ERRORS),
        }
    job["rounds"].append(
        {
            "asset_id": asset,
            "background": job.get("background"),
            "design": job["design"],
            "panel": job["panel"],
            "reason": reason,
            "review": review,
            "review_route":route,
        }
    )
    job["asset_id"] = asset
    with store.connection() as db:
        jobs.save(db, job)
    check_current(store, job)
    remember_suggestions(store, job, job["rounds"][-1])
    return review


def run_rounds(store, job, brief, reference, body_images, excluded):
    from .cover_assessment import MAX_ATTEMPTS, best, choose
    from .outcomes import StageSkipped

    from .cover_recheck import recover
    job["rounds"] = []
    if recover(store, job, brief):
        return
    for attempt in range(MAX_ATTEMPTS):
        check_current(store, job)
        polishing = best(job) is not None
        if polishing:
            # Minor adjustments are layout-only, reusing the current background.
            brief["image_model"] = False
        brief["choose_first_image"] = bool(body_images and attempt == 0)
        image = body_images[0] if brief["choose_first_image"] else reference
        try:
            rendered = render_round(store, job, brief, image)
        except StageSkipped:
            raise
        except Exception as exc:
            if not polishing or job.get("dispatch_pending"):
                raise
            job["revision_error"] = str(exc)[:800]
            choose(store, job, "优化未完成，保留已通过评审的封面")
            return
        if rendered is None:
            return
        asset, reason = rendered
        if asset in excluded or any(row["asset_id"] == asset for row in job["rounds"]):
            if polishing:
                choose(store, job, "优化未产生新版本，保留原封面")
                return
            if asset in excluded and attempt + 1 < MAX_ATTEMPTS:
                brief.setdefault("avoid_designs", []).append(job["design"])
                continue
            raise ValueError(
                "这次没有生成不同的封面，请再试一次"
                if asset in excluded
                else "候选封面没有变化，请人工核对上一轮意见"
            )
        review = review_round(store, job, brief, asset, reason)
        if finish_round(store, job, review, polishing, attempt + 1 == MAX_ATTEMPTS):
            return
        brief.update(
            previous=job["design"],
            review=review,
            has_background=bool(job.get("background")),
        )
        if review["decision"] == "redesign":
            brief.setdefault("avoid_designs", []).append(job["design"])


def finish_round(store, job, review, polishing, at_limit):
    from .cover_assessment import choose

    if review["decision"] == "block":
        if polishing:
            return choose(store, job, "优化版被拦截，保留此前合格的封面")
        raise ValueError("封面已拦截，需人工处理：" + "；".join(review["issues"]))
    if review["decision"] == "accept":
        return choose(store, job, "封面达到 90 分，结束评审")
    if polishing:
        return choose(
            store,
            job,
            "优化结束，采用评分最高的合格封面"
            if review["pass"]
            else "优化版未通过，保留已通过评审的封面",
        )
    if review["pass"] is None:
        if review.get("technical"):
            raise ModelOutputError(review["reason"])
        raise ValueError(review["reason"])
    if (
        len(job["rounds"]) > 1
        and review["issues"]
        and review["issues"] == job["rounds"][-2]["review"]["issues"]
    ):
        raise ValueError("修订后同一问题仍然存在，请查看两版候选")
    if at_limit:
        if choose(store, job, "已达到修订上限，采用合格封面"):
            return True
        raise ValueError("封面两轮修订后仍未通过，请查看评审详情")
    return False


def candidate(store, kind, identity, revision, title, *, automatic, purpose='', subtitle='', manuscript_body='', previous=None, feedback=None):
    version = store.policy()[0]
    key = hashlib.sha256(encoded([kind, identity, version, revision, title, purpose, manuscript_body]).encode()).hexdigest()
    engine.check_plugin()
    prior = prior_background(store, kind, identity, revision, previous, automatic)
    previous = prior['id'] if prior else None
    reuse = bool(prior and prior.get('background'))
    request = {'kind': kind, 'origin_id': identity, 'request_id': key, 'version': version,
               'revision': revision, 'title': title, 'subtitle': subtitle, 'excerpt': manuscript_body[:6000],
               'mode': 'reuse' if reuse else 'ai', 'previous': previous}
    if feedback:
        request['feedback'] = feedback
    result = jobs.start(store, request, automatic=automatic, synchronous=True)
    if automatic and not feedback and kind == 'content' and result['state'] == 'failed':
        from .cover_assessment import allow_template
        if allow_template(result):
            result = title_fallback(store, result)
    if result['state'] != 'completed':
        if result.get('technical') and result['state'] == 'failed':
            raise ModelOutputError(result['error'])
        raise ValueError(result.get('error') or '封面设计尚未完成')
    from .designer_apply import verified
    with store.connection() as db:
        verified(store, db, result)
    return result

def title_fallback(store, failed):
    """A separate, local-only result keeps the failed artwork and its review intact."""
    from .batch_cancellation import check
    from .workspace_execution import check_running

    key = 'designer-template:' + failed['digest']
    with store.connection() as db:
        if db.execute('SELECT 1 FROM objects WHERE id=? AND kind=?', (key, jobs.KIND)).fetchone():
            return jobs.read(db, key)
    draft = check_current(store, failed)
    title = draft['title']
    design = title_design(title)
    job = {**failed, 'id': key, 'digest': key.split(':', 1)[1], 'mode': 'template', 'design': design,
           'panel': 'bottom', 'background': None, 'parent_job': failed['id'], 'charged': False,
           'image_calls': 0, 'rounds': [], 'state': 'completed', 'template_fallback': failed.get('error', '')}
    job.pop('error', None)
    job['asset_id'] = engine.render(store, job)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        check(store, db=db)
        check_running(store, db=db)
        jobs.current(db, failed)
        db.execute('INSERT OR IGNORE INTO objects VALUES (?,?,?,?)', (key, jobs.KIND, encoded(job), now_iso()))
        return jobs.read(db, key)


def prior_background(store, kind, identity, revision, previous, automatic):
    with store.connection() as db:
        if previous:
            return jobs.read(db, previous)
        if not automatic or kind != 'content':
            return None
        legacy = 'designer-auto:' + identity
        if not db.execute("SELECT 1 FROM objects WHERE id=? AND kind=?", (legacy, jobs.KIND)).fetchone():
            return None
    job = jobs.status(store, legacy)
    if job['state'] in ('running', 'queued', 'unknown') or (job.get('charged') and not job.get('background')):
        raise ValueError('已有封面任务执行中或付费结果待核对，请先核对原任务')
    return job if job['revision'] == revision and job.get('background') else None

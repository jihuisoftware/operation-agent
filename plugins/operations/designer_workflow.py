"""Bind plugin design decisions and revision-specific candidates to operations budgets."""
import hashlib
import logging
from types import SimpleNamespace

from . import designer_jobs as jobs, designer_render as engine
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
    budget = reserve_call(store, policy, day, manual=not job['automatic'])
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


def article_images(draft):
    images = draft.get('asset_ids', [])
    return images if draft.get('cover_origin') == 'article_image' else images[1:]


def design_cover(store, job):
    from .template_fallback import no_image_model
    from .visual_sets import asset_bytes
    from .writing_document import project
    draft = check_current(store, job)
    policy = store.policy()[1]
    manuscript = project(draft['document']) if job['kind'] == 'writing' else draft
    body = manuscript['body']
    ordered = manuscript.get('asset_ids', [])
    referenced = set(ordered)
    if draft.get('cover_asset_id'):
        referenced.add(draft['cover_asset_id'])
    from .model_inputs import assets
    existing = assets([a for a in store.objects('asset') if a['id'] in referenced and a.get('authorized') and not a.get('revoked')]) if referenced else []
    brief = {'existing_images': existing[:18], **job['spec'], 'body': job.get('excerpt') or body[:6000], 'audience': policy.get('audience'), 'channel': '小红书',
             'has_background': bool(job.get('background')), 'image_model': not no_image_model() and not (job['automatic'] and policy.get('image_mode') == 'basic')}
    available = {a['id'] for a in existing}
    originals = {a['id'] for a in existing if not any(a.get(key) for key in
                 ('generated_typography', 'designer_cover', 'generated_magazine'))}
    reference = (job.get('background') or next((key for key in ordered if key in originals), None)
                 or next((key for key in [draft.get('cover_asset_id'), *ordered] if key in available), None))
    brief['topic'] = policy.get('topic', '')
    from .operator_memory import retrieve
    from .policy import local_day
    preferences = retrieve(store,local_day(policy), '封面 '+brief['topic'], platform='xiaohongshu')
    if preferences:
        brief['business_experience'] = preferences
    body_images = article_images(draft) if job['automatic'] and job['kind'] == 'content' else []
    previous = previous_previews(store, job)
    excluded = set(previous)
    if job.get('quick_preview') and ordered:
        excluded.add(ordered[0])
    if previous:
        brief['avoid_designs'] = list(previous.values())[:20]
    job['rounds'] = []
    for attempt in range(3):
        check_current(store, job)
        choose_first = bool(body_images and attempt == 0)
        brief['choose_first_image'] = choose_first
        image = body_images[0] if choose_first else reference
        choice = model_step(store, job, 'design', brief, asset_bytes(store, image) if image else None)
        if choose_first:
            decision = choice.get('cover_choice')
            if decision not in ('use_first', 'design_new'):
                raise ValueError('封面设计未返回首图判断')
            job.update(cover_choice=decision, choice_reason=choice['reason'])
            if decision == 'use_first':
                check_current(store, job)
                job.update(state='completed', asset_id=image, background=None)
                return
        job.update(design=choice['design'], panel=choice['panel'])
        check_current(store, job)
        prompt = choice.get('background_prompt')
        if job['mode'] == 'ai' and brief['image_model'] and prompt:
            jobs.reserve_dispatch(store, job)
            job['background'] = engine.generate_background(store, prompt)
            job['dispatch_pending'] = False
            with store.connection() as db:
                jobs.save(db, job)
        asset = engine.render(store, job)
        if asset in excluded:
            brief.setdefault('avoid_designs', []).append(job['design'])
            if attempt == 2:
                raise ValueError('这次没有生成不同的封面，请再试一次')
            continue
        if any(r['asset_id'] == asset for r in job['rounds']):
            raise ValueError('候选封面没有变化，请人工核对上一轮意见')
        check_current(store, job)
        try:
            review = model_step(store, job, 'review', {'title': brief['title'], 'subtitle': brief.get('subtitle', ''), 'body': brief['body'][:1500], 'business_experience':preferences},
                                asset_bytes(store, asset))['review']
        except Exception as exc:
            logging.getLogger(__name__).exception('Cover candidate review failed for %s', job['id'])
            review = {'pass': None, 'reason': '视觉检查不可用：' + str(exc), 'issues': []}
        job['rounds'].append({'asset_id': asset, 'background': job.get('background'), 'design': job['design'], 'reason': choice['reason'], 'review': review})
        job['asset_id'] = asset
        with store.connection() as db:
            jobs.save(db, job)
        check_current(store, job)
        if review.get('pass') is True and not review.get('issues'):
            job['state'] = 'completed'
            return
        if review.get('pass') is None:
            raise ValueError(review['reason'])
        if len(job['rounds']) > 1 and review.get('issues') and review['issues'] == job['rounds'][-2]['review'].get('issues'):
            raise ValueError('修订后同一问题仍然存在，请查看两版候选')
        brief.update(previous=job['design'], review=review, has_background=bool(job.get('background')))
    raise ValueError('封面两轮修订后仍未通过，请查看评审详情')


def candidate(store, kind, identity, revision, title, *, automatic, purpose='', subtitle='', manuscript_body='', previous=None):
    version = store.policy()[0]
    key = hashlib.sha256(encoded([kind, identity, version, revision, title, purpose, manuscript_body]).encode()).hexdigest()
    engine.check_plugin()
    prior = prior_background(store, kind, identity, revision, previous, automatic)
    previous = prior['id'] if prior else None
    reuse = bool(prior and prior.get('background'))
    result = jobs.start(store, {'kind': kind, 'origin_id': identity, 'request_id': key, 'version': version,
                                'revision': revision, 'title': title, 'subtitle': subtitle, 'excerpt': manuscript_body[:6000], 'mode': 'reuse' if reuse else 'ai', 'previous': previous},
                        automatic=automatic, synchronous=True)
    if automatic and kind == 'content' and result['state'] == 'failed':
        result = title_fallback(store, result)
    if result['state'] != 'completed':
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
    design = {'title': title, 'subtitle': '', 'eyebrow': '', 'keywords': [], 'template': 'xiaohongshu',
              'style': 'soft', 'variant': 'frame', 'size': 'normal', 'palette': 'pink'}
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

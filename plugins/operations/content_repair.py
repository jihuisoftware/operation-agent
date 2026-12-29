"""Bounded idle repairs of daily drafts, with normal review and release gates."""
import logging

from . import content_release, content_revision, review_policy
from .model_errors import TECHNICAL_ERRORS, ModelServiceUnavailable
from .outcomes import StageSkipped
from .repair_queue import MAX_REPAIRS, candidates, needs_redesign

LABELS = {'cover': '重做封面', 'text': '修订正文', 'combined': '修订正文和配图', 'check': '重新检查图文'}


def upcoming_repairs(store, version, policy, now):
    from .plan_reruns import day_owner
    from .review_retries import review_window
    from .upcoming import item

    window = review_window(store, policy, now)
    if not window:
        return
    day, settings = window
    with store.connection() as db:
        if day_owner(db, day):
            return
    for draft, kind, _, slot, attempt in candidates(store, day, version, policy, settings):
        step = item(day, 'content_repair', slot, None)
        step['intent'] = (f"第 {attempt}/{MAX_REPAIRS} 次修复 · 今日空闲时为“{draft['title']}”"
                          f"{LABELS[kind]}，复检通过后按当前规则排期。")
        yield step


def redesign(store, draft, proposed, version, feedback):
    from .designer_apply import verified
    from .designer_workflow import article_images, candidate
    from .template_fallback import no_image_model, unstarted

    if draft.get('visual_required'):
        with store.connection() as db:
            if not no_image_model() or not unstarted(db, draft):
                raise StageSkipped('组图需要人工核对，保留原稿')
    images = article_images(draft, feedback)
    # A failed design is cached by request ID. Only deduplicate within this repair run.
    job = candidate(store, 'content', draft['id'], content_release.fingerprint(draft), proposed['title'],
                    automatic=True, purpose=f'review-repair:{store.current_run_id}',
                    previous=draft.get('designer_background_job'),
                    manuscript_body=proposed['body'], feedback={**feedback, 'decision': 'redesign'})
    with store.connection() as db:
        verified(store, db, job, retained_images=images)
    assets = list(dict.fromkeys([job['asset_id'], *images]))
    if assets == draft.get('asset_ids'):
        raise ValueError('未生成不同的封面，保留原稿')
    origin = 'article_image' if job.get('cover_choice') == 'use_first' else 'designer'
    value = {**proposed, 'asset_ids': assets, 'cover_origin': origin, 'designer_background_job': job['id'],
             'designer_applied_title': proposed['title'], 'visual_required': False, 'cover_error': '', 'cover_technical': False,
             'version': version, 'state': 'needs_review', 'review_pending': True, 'ready': False,
             'quality': {'pass': False, 'reason': '封面已更新，等待图文复检'}}
    value.pop('automatic_review', None)
    return value


def repair(store, draft, kind, feedback, version, policy):
    if kind == 'cover':
        value = redesign(store, draft, draft, version, feedback)
        content_revision.guard(store, policy, version, draft)
        return content_revision.replace_revision(store, draft, value, version)
    if kind in ('text', 'combined'):
        sources = [s for s in store.objects('source') if s['id'] in draft['source_ids']]
        revised, error = content_revision.revise(store, policy, draft['day'], version, draft, sources,
                                                 repair=True, visual_feedback=feedback if kind == 'combined' else None)
        if revised is None:
            raise ValueError(error)
        return revised
    return draft


def execute(store, draft, kind, feedback, version, policy, settings, now):
    from .automatic_review import evaluate
    from .automatic_schedule import schedule_one

    identity = draft['id']
    store.progress(f"正在为“{draft['title']}”{LABELS[kind]}", {'content_id': identity})
    content_revision.guard(store, policy, version, draft)
    if review_policy.get(store) != settings or content_release.manuscript(store, identity) != draft:
        raise StageSkipped('稿件或审核策略已变化，取消本次修复')
    content_release.validate(store, draft, require_assets=kind != 'cover' and not feedback.get('preflight'))
    if kind == 'combined' and not feedback:
        from .review_scores import score
        from .visual_review import for_content
        store.progress('补查旧稿的封面和配图', {'content_id': identity})
        feedback = for_content(store, draft)
        if feedback.get('technical'):
            raise ModelServiceUnavailable(feedback['reason'])
        if not needs_redesign(feedback, score(feedback, 'visual'), settings):
            kind = 'text'
    updated = repair(store, draft, kind, feedback, version, policy)
    content_revision.guard(store, policy, version, updated)
    store.progress('正在按当前策略复检正文和图片', {'content_id': identity})
    decision = evaluate(store, updated, settings, recheck=True, expected_version=version)
    if decision.get('check_interrupted'):
        raise ModelServiceUnavailable(decision['reason'])
    if not decision['approved']:
        text = content_release.manuscript(store, identity).get('quality') or {}
        visual = decision.get('visual_feedback') or {}
        details = [item.get('reason') for item in (text, visual) if item.get('pass') is not True]
        return 'needs_attention', ' · '.join(filter(None, (decision['reason'], *details)))
    release = schedule_one(store, identity, now)
    return 'completed', '复检通过，已进入发布排期' if release else '复检通过，等待发布条件满足'


def repair_next(store, day, version, policy, settings, now):
    from .analysis_runs import AnalysisCancelled
    from .execution_pause import ExecutionPaused

    task = next(candidates(store, day, version, policy, settings), None)
    if not task:
        return
    draft, kind, feedback, slot, attempt = task
    run = store.start_run(day, 'content_repair', slot, version)
    if not run:
        return
    try:
        state, reason = execute(store, draft, kind, feedback, version, policy, settings, now)
    except (StageSkipped, AnalysisCancelled, ExecutionPaused) as exc:
        state, reason = 'skipped', str(exc)
    except TECHNICAL_ERRORS as exc:
        store.put('repair_interruption', {'content_id': draft['id'], 'attempt': attempt, 'error': str(exc)[:800]},
                  'repair-interruption:' + run)
        state, reason = 'needs_attention', '技术异常，本次不计入内容修复次数 · ' + str(exc)
    except ValueError as exc:
        state, reason = 'needs_attention', str(exc)
    except Exception as exc:
        logging.getLogger(__name__).exception('Manuscript repair failed')
        state, reason = 'failed', str(exc)
    detail = f"第 {attempt}/{MAX_REPAIRS} 次修复 · {LABELS[kind]} · {draft['title']} · {reason}"
    store.finish_run(run, state, detail[:1500])

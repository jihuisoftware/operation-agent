"""Source-bound production revisions and separately claimed idle repairs."""
import json

from .policy import now_iso
from .repair_queue import MAX_REPAIRS
from .store import encoded

MAX_REVISIONS = 2
REVIEW_VERSION = 4


def root(store, draft):
    from .content_release import manuscript
    return manuscript(store, draft.get('revision_root_id') or draft['id'])


def unreleased(db, draft):
    from .content_release import fingerprint
    from .outcomes import StageSkipped
    from .revision_lineage import require_current

    require_current(db, draft["id"])
    row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (draft["id"],)).fetchone()
    current = json.loads(row[0]) if row else None
    if not current or fingerprint(current) != fingerprint(draft):
        raise ValueError("稿件已变化，请刷新后重新检查")
    released = db.execute("SELECT 1 FROM objects WHERE kind='content_release' AND json_extract(data,'$.content_id')=? "
                          "AND json_extract(data,'$.state')!='cancelled'", (draft["id"],)).fetchone()
    if released or db.execute(
            "SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?",
            (draft["id"],)).fetchone():
        raise StageSkipped("稿件已审核排期或已有发布记录，保留原版本，不自动修订")
    return current


def guard(store, policy, version, draft):
    from .plan_controls import check_cancelled
    from .industry import check_public_context
    check_cancelled(store)
    store.renew()
    if store.policy() != (version, policy):
        raise ValueError('修订或检查期间规则已变化，草稿已保留')
    check_public_context(store, draft, policy, draft['day'])
    if (draft.get("selected_topic") or {}).get("creative_brief"):
        from .creative_cards import require
        from .organization import production_evidence
        topic = draft["selected_topic"]
        _, evidence = production_evidence(store, policy, draft["day"], topic["source_ids"])
        require(store, policy, topic, evidence)
    with store.connection() as db:
        db.execute("BEGIN")
        unreleased(db, draft)


def reserve(store, draft, version, *, repair=False):
    from .draft_feedback import guard_automatic
    from .run_scope import annotate
    root_id = draft.get('revision_root_id') or draft['id']
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != version:
            raise ValueError('规则已变化，停止自动修订')
        current = unreleased(db, draft)
        guard_automatic(db, draft)
        saved = current if root_id == draft["id"] else json.loads(
            db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (root_id,)).fetchone()[0])
        count = saved.get('auto_revision_attempts', 0)
        if count >= MAX_REVISIONS + (MAX_REPAIRS if repair else 0):
            return None
        count += 1
        saved['auto_revision_attempts'] = count
        db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(saved), root_id))
        identity = f'content-revision:{root_id}:{count}'
        if repair:
            # A technical failure releases the logical revision number but keeps its receipt.
            identity += f':{store.current_run_id}'
        attempt = annotate(store, {'id': identity, 'root_id': root_id, 'parent_content_id': draft['id'], 'revision': count,
                                  'state': 'running', 'created': now_iso(), 'review': draft['quality']})
        db.execute("INSERT INTO objects VALUES (?, 'content_revision_attempt', ?, ?)", (identity, encoded(attempt), attempt['created']))
    return attempt


def finish(store, attempt, **result):
    from .collection_ledger import write
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if result.get('technical'):
            db.execute("""UPDATE objects SET data=json_set(data,'$.auto_revision_attempts',?)
                          WHERE kind='content' AND id=? AND json_extract(data,'$.auto_revision_attempts')=?""",
                       (attempt['revision'] - 1, attempt['root_id'], attempt['revision']))
        write(store, db, 'content_revision_attempt', attempt['id'], {**attempt, **result, 'ended': now_iso()})
    store.event('content_revision_' + result['state'], {'revision_id': attempt['id'], **result})


def revised_cover(store, parent, proposed, *, regenerate_magazine=True):
    if regenerate_magazine and parent.get('visual_required') and any(proposed.get(key) != parent.get(key) for key in ('title', 'body')):
        return {**proposed, 'asset_ids': [], 'visual_required': True}
    from .content_cover import with_candidate
    original = parent.get('asset_ids') or []
    generated = parent.get('cover_origin') in ('generated_typography', 'designer')
    replace = bool(original and generated and proposed['title'] != parent['title'])
    if regenerate_magazine and replace:
        return {**proposed, 'designer_required': True}
    return with_candidate(store, proposed, parent, replace=replace)


def review_points(draft, visual_feedback):
    """Keep recent issues for verification, never as instructions to remove current pages."""
    previous = draft.get('previous_issues') or {}
    visual = visual_feedback or (draft.get('automatic_review') or {}).get('visual_feedback') or {}
    result = {}
    for kind, review in (('text', draft.get('quality') or {}), ('visual', visual)):
        notes = []
        for issue in review.get('issues') or []:
            if isinstance(issue, dict):
                issue = ' '.join(str(issue[key]) for key in ('quote', 'message', 'suggestion') if issue.get(key))
            if issue:
                notes.append(str(issue)[:360])
        if not notes and review.get('pass') is False and review.get('reason') and not draft.get('review_pending'):
            notes.append(str(review['reason'])[:360])
        if notes or previous.get(kind):
            result[kind] = list(dict.fromkeys([*notes, *previous.get(kind, [])]))[:12]
    return result


def replace_revision(store, draft, proposed, version, *, visual_feedback=None):
    from .content_edits import write
    from .content_release import fingerprint, load
    from .folder_files import flush, queue
    from .revision_lineage import require_current
    identity = draft['id']
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        require_current(db, identity)
        row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
        if not row:
            raise ValueError('稿件已移除，停止自动修订')
        current = json.loads(row[0])
        if current.get('review_control_revision') != draft.get('review_control_revision'):
            raise ValueError('审核状态已变化，停止自动修订')
        if draft.get('automatic_review'):
            from .review_policy import read
            if (current.get('automatic_review') != draft['automatic_review']
                    or read(db)['revision'] != draft.get('review_policy_revision') or load(db, identity)):
                raise ValueError('审核决定或策略已变化，停止自动修订')
        if fingerprint(current) != fingerprint(draft) or db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0] != version:
            raise ValueError('稿件或规则已变化，请刷新后修订')
        if (load(db, identity) or {}).get('state') not in (None, 'cancelled') or db.execute(
                "SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?", (identity,)).fetchone():
            raise ValueError('稿件已排期或已有发布记录，停止修订')
        # Preserve the attempt counter, provenance and any manual release requirement.
        inherited = ('auto_revision_attempts', 'require_operator_release', 'authorship', 'scope_topic',
                     'business_id', 'topic_id', 'debug_id', 'run_id', 'manual_run_id')
        value = {**{k: current[k] for k in inherited if k in current}, **proposed, 'id': identity}
        if points := review_points(current, visual_feedback):
            value['previous_issues'] = points
        write(db, identity, current, value)
        pending_file = queue(store, db, 'content', identity, value)
    if pending_file:
        flush(store, 'content', identity)
    return value


def revision_assets(store, draft):
    assets = []
    with store.connection() as db:
        db.execute('BEGIN')
        for key in draft.get('asset_ids', []):
            row = db.execute("SELECT data FROM objects WHERE kind='asset' AND id=?", (key,)).fetchone()
            asset = json.loads(row[0]) if row else {}
            if not asset.get('authorized') or asset.get('revoked'):
                raise ValueError('稿件素材已撤回或不可用，请重新核对')
            assets.append({**asset, 'id': key})
    return assets


def revision_input(store, policy, day, draft, sources, attempt, assets, visual_feedback=None):
    from .creative_writing import inspiration, card_of
    from .content import public_history
    from .content_evidence import review_sources
    from .writing_preferences import instructions
    from . import model_inputs as inputs

    return inputs.checked(store, 'content_revision', {
        'task': 'revise_content', 'revision': attempt['revision'], 'policy': inputs.policy(policy),
        'writing_skill': instructions(draft.get('writing_skill')),
        'draft': inputs.fields(draft, ('title', 'body', 'source_ids', 'asset_ids')),
        'review': draft['quality'], 'sources': inspiration(review_sources(draft, sources), card_of(draft)), 'assets': inputs.assets(assets),
        **({'visual_feedback': visual_feedback} if visual_feedback else {}),
        'cover': draft.get('cover'), 'selected_topic': inputs.selected_topic(draft.get('selected_topic')),
        'history': inputs.history(public_history(store, policy, day))})


def revise(store, policy, day, version, draft, sources, *, repair=False, session=None, visual_feedback=None):
    from .content import validate_content
    from . import content_writer
    from .outcomes import StageSkipped
    from .analysis_runs import AnalysisCancelled
    from .model_errors import TECHNICAL_ERRORS
    from . import model_inputs as inputs
    guard(store, policy, version, draft)
    attempt = reserve(store, draft, version, repair=repair)
    if not attempt:
        if repair:
            return None, '已达到稿件审核修复上限，请人工检查'
        return None, '已达到两轮自动修订上限，请人工检查'
    try:
        from .retained_citations import review_inputs
        sources = review_inputs(store, policy, draft, sources)
        assets = revision_assets(store, draft)
        data = revision_input(store, policy, day, draft, sources, attempt, assets, visual_feedback)
        progress = "正在根据审核意见修复正文" if repair else f"正在自动修订第 {attempt['revision']}/{MAX_REVISIONS} 轮"
        store.progress(progress, {'content_id': draft['id'], 'review': draft['quality']})
        generated = content_writer.revise(session, store, policy, day, data)
        guard(store, policy, version, draft)
    except AnalysisCancelled as exc:
        finish(store, attempt, state='cancelled', error=str(exc))
        raise
    except TECHNICAL_ERRORS as exc:
        finish(store, attempt, state='failed', error=str(exc), technical=repair)
        if repair:
            raise
        return None, '自动修订未完成：' + str(exc)
    except StageSkipped as exc:
        finish(store, attempt, state='failed', error=str(exc))
        return None, '自动修订未完成：' + str(exc)
    except Exception as exc:
        finish(store, attempt, state='failed', error=str(exc))
        raise
    proposed = {**inputs.fields(generated, ('title', 'body', 'source_ids')), 'asset_ids': draft.get('asset_ids', [])}
    from .creative_writing import bind, card_of
    try:
        validate_content(proposed, sources, assets)
        bind(proposed, card_of(draft), text_only=True)
    except (ValueError, TypeError) as exc:
        finish(store, attempt, state='failed', error=str(exc))
        return None, '修订结果格式或引用无效，原草稿已保留：' + str(exc)
    if all(proposed.get(key) == draft.get(key) for key in ('title', 'body', 'source_ids', 'asset_ids')) and proposed.get('cover', draft.get('cover')) == draft.get('cover'):
        finish(store, attempt, state='failed', error='模型没有产生有效修改')
        return None, '自动修订未产生有效修改，原草稿已保留'
    if not draft.get('designer_required'):
        proposed = revised_cover(store, draft, proposed)
    evidence = [row for row in draft.get('organized_evidence', []) if row['id'] in proposed['source_ids']]
    child = {**proposed, **inputs.fields(draft, ('writing_skill', 'analysis_context', 'selected_topic', 'production_input', 'writing_outline_id', 'draft_mode', 'cover_origin', 'visual_required', 'designer_required', 'designer_background_job', 'designer_applied_title', 'template_fallback', 'review_policy_revision')),
             'day': day, 'version': version, 'created': now_iso(), 'ready': False, 'state': 'needs_review', 'review_pending': True,
             'quality': {'pass': False, 'reason': '修订版本已保存，等待复检'},
             'revision_root_id': attempt['root_id'], 'revision_index': attempt['revision'], 'revision_reason': draft['quality'],
             'organized_evidence': evidence, 'organization_ids': [row['organization_id'] for row in evidence]}
    if draft.get('designer_required') and (draft['body'] != proposed['body'] or draft['title'] != proposed['title']):
        from .designer_workflow import article_images
        if article_images(draft):
            child.pop('designer_applied_title', None)
    try:
        if repair and child.get('designer_required') and (visual_feedback or child.get('designer_applied_title') != child['title']):
            from .content_repair import redesign
            if draft['quality'].get('preflight'):
                from .content import check_content
                checked = check_content(store, policy, day, version, child, sources, retry_origin=draft)
                guard(store, policy, version, draft)
                if checked.get('pass') is not True or checked.get('issues'):
                    raise ValueError('修订仍未通过正文预检，保留原稿，不生成封面')
            feedback = visual_feedback or {'reason': '正文修订后，请根据新标题和正文重做封面'}
            child = redesign(store, draft, child, version, {**feedback, 'text_issues': draft['quality'].get('issues', [])})
            guard(store, policy, version, draft)
        child = replace_revision(store, draft, child, version, visual_feedback=visual_feedback)
    except Exception as exc:
        finish(store, attempt, state='failed', error=str(exc), technical=repair and isinstance(exc, TECHNICAL_ERRORS))
        raise
    finish(store, attempt, state='completed', content_id=child['id'])
    return child, ''

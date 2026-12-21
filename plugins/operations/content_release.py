"""Human review binds one immutable manuscript and one scheduled publication."""
from datetime import datetime, UTC
import hashlib
import json

from .store import encoded
from .policy import now_iso
from . import asset_consent


def fingerprint(content):
    keys = ('title', 'body', 'asset_ids', 'source_ids', 'organization_ids', 'analysis_context')
    value = {key: content.get(key) for key in keys}
    value.update({key: content[key] for key in ('editor_document', 'editor_document_version', 'authorship', 'edit_revision') if key in content})
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def load(db, identity):
    row = db.execute("SELECT data FROM objects WHERE kind='content_release' AND id=?", ('content-release:' + identity,)).fetchone()
    return json.loads(row[0]) if row else None


def manuscript(store, identity):
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
    if not row:
        raise ValueError('内容不存在')
    return {**json.loads(row[0]), 'id': identity}


def validate(store, content, *, require_assets=True):
    from .content import validate_content
    from .publication_snapshot import asset_bytes
    sources = store.objects('source')
    assets = [a for a in store.objects('asset') if a.get('authorized') and not a.get('revoked')]
    validate_content(content, sources, assets, require_assets=require_assets)
    for asset in assets:
        if asset['id'] in content['asset_ids']:
            asset_bytes(asset, store)
    from .organization import material_id
    signatures = content.get('organization_ids')
    if signatures and any(material_id(store.policy()[1], row) not in signatures for row in sources if row['id'] in content['source_ids']):
        raise ValueError('来源依据已变化，请修改内容后重新审核')
    return {row['id']: material_id(store.policy()[1], row) for row in sources if row['id'] in content['source_ids']}


def account(store, policy):
    from .login_status import catalog
    login = next(row for row in catalog(store)['platforms'] if row['id'] == 'xiaohongshu')
    identity = policy['account_id'] or login['account_id']
    if not identity:
        raise ValueError('请先登录并确认发布账号')
    scope = store.workspace.resolve(store.scope['business_id'], store.scope['id'])['account'] if store.workspace else ''
    return identity, scope


def review(store, identity, body, *, automatic=None, preview_at=None):
    if 'publish_at' in body:
        raise ValueError('稿件改为按账号自动排期，请刷新后重新审核')
    if type(body.get('expected_revision')) is not int or body['expected_revision'] < 0:
        raise ValueError('审核版本无效，请刷新')
    content = manuscript(store, identity)
    version, policy = store.policy()
    if body.get('version') != version or body.get('content_revision') != fingerprint(content):
        raise ValueError('规则或稿件已变化，请刷新后重新审核')
    consent = asset_consent.observe(store, content)
    source_signatures = validate(store, content)
    who, scope = account(store, policy)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        from .business_run import active
        if not active(store, db):
            raise ValueError('业务已切换，不能确认旧排期')
        if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != version:
            raise ValueError('规则已变化，请重新审核')
        row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
        if not row:
            raise ValueError('稿件已移除，请刷新')
        current = json.loads(row[0])
        from .revision_lineage import require_current
        require_current(db, identity)
        if fingerprint(current) != body['content_revision']:
            raise ValueError('稿件已变化，请重新审核')
        from .draft_feedback import require_review
        require_review(db, identity, body, automatic)
        if current.get('kanban_target'):
            from .execution.xhs_account import account_problem
            problem = account_problem(db, store.scope['business_id'], current['kanban_target'], who)
            if problem:
                raise ValueError(problem)
        from .analysis_publication import check
        check(db, {'kind': 'publish', 'content': content, 'human_review': True}, policy)
        previous = load(db, identity)
        if (previous or {}).get('revision', 0) != body.get('expected_revision'):
            raise ValueError('审核排期已变化，请刷新')
        now = getattr(store, 'execution_now', None) or datetime.now(UTC)
        value = {'content_id': identity, 'content_revision': fingerprint(content), 'revision': body['expected_revision'] + 1,
                 'version': version, 'account_id': who, 'account_scope': scope, 'state': 'scheduled',
                 'publish_at': None, 'reviewed_at': now.isoformat(), 'reviewer': 'human',
                 'asset_consent': asset_consent.confirm(store, db, current, consent, body)}
        if automatic is not None:
            if current.get('require_operator_release'):
                raise ValueError('该稿件等待用户确认发布')
            from .automatic_review import authorize_decision
            authorize_decision(db, current, automatic)
            if (automatic.get('account_id'), automatic.get('account_scope')) != (who, scope):
                raise ValueError('账号已变化，自动审核已失效')
            value.update(reviewer='automatic', automatic_review=automatic)
        from .account_calendar import approval_policy
        from .publication_conflict import assign_after_review
        value.update(approval_policy=approval_policy(policy), reviewed_version=version)
        if store.workspace:
            from .account_calendar import account_key
            if scope != account_key(store,db):
                raise ValueError('关联账号已变化，请重新审核')
        assign_after_review(store, db, policy, now, value, content, preview_at)
        if preview_at and (not value['publish_at'] or datetime.fromisoformat(value['publish_at']) <= now):
            raise ValueError('确认的发布时间已失效，请重新预览')
        if 'confirmed_sources' in body and source_signatures != body['confirmed_sources']:
            raise ValueError('资料依据已变化，请重新确认')
        confirmed = body.get('confirmed_target')
        if confirmed is not None and any(value.get(k) != confirmed.get(k) for k in ('account_id','account_scope','publish_at')):
            raise ValueError('账号或发送时段已变化，请重新确认')
        if confirmed is not None:
            value['confirmed_target'] = confirmed
        value['source_signatures'] = source_signatures
        if not sources_unchanged(db, value, policy):
            raise ValueError('审核期间来源已变化，请刷新后重新核对')
        # An upsert lets the due-history trigger see the outgoing approval on re-review.
        db.execute("INSERT INTO objects VALUES (?, 'content_release', ?, ?) ON CONFLICT(id) DO UPDATE SET "
                   "kind=excluded.kind,data=excluded.data,created=excluded.created",
                   ('content-release:' + identity, encoded(value), now_iso()))
    store.event('content_approved', value)
    return value


def cancel(store, identity, revision):
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        value = load(db, identity)
        if not value or value['revision'] != revision:
            raise ValueError('审核排期已变化，请刷新')
        from .content_edits import latest_action
        if latest_action(db, identity, manuscript(store, identity)):
            raise ValueError('发布动作已建立，请在执行记录中核对或取消，不能假定撤回成功')
        value.pop('conflict', None)
        value.update(state='cancelled', revision=revision + 1, detail='已取消审核与排期')
        from .review_policy import hold_manuscript
        hold_manuscript(db, identity, '人工取消排期，等待人工审核')
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(value), 'content-release:' + identity))
    return value


def debug_publication(action):
    return action.get('kind') == 'publish' and bool(action.get('debug_authorization') or
            str(action.get('manual_run_id', '')).startswith('debug:'))


def requires_review(action):
    return bool(action.get('release_revision', action.get('human_review'))) or debug_publication(action)


def authorization(store, db, action, version, policy):
    if action['kind'] != 'publish':
        return False
    if not action.get('release_revision', action.get('human_review')):
        return False
    value = load(db, action['content']['id'])
    if debug_publication(action) and (not value or value.get('reviewer') != 'human' or value['state'] != 'scheduled'):
        return False
    if not value or value['state'] not in {'scheduled', 'paused', 'needs_attention'} or value['version'] != version or action.get('release_revision', action.get('human_review')) != value['revision']:
        return False
    row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (action['content']['id'],)).fetchone()
    current = json.loads(row[0]) if row else {}
    if current.get('kanban_target'):
        from .execution.xhs_account import account_problem
        if value.get('reviewer') not in {'human', 'automatic'} or account_problem(db, store.scope['business_id'], current['kanban_target'], action['account_id']):
            return False
    if not row or fingerprint(current) != value['content_revision']:
        return False
    if value.get('reviewer') == 'automatic':
        from .automatic_review import decision_current
        if current.get('require_operator_release') or not decision_current(db, current, value.get('automatic_review') or {}):
            return False
    if not asset_consent.current(db, current, value, store) or not sources_unchanged(db, value, policy):
        return False
    scope = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0] if store.workspace else ''
    return (value['content_revision'] == fingerprint(action['content']) and value['account_id'] == action['account_id']
            and value['account_scope'] == scope and datetime.fromisoformat(value['publish_at']) <= (getattr(store, 'execution_now', None) or datetime.now(UTC)))


def sources_unchanged(db, release, policy):
    from .organization import material_id
    for identity, signature in release.get('source_signatures', {}).items():
        row = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone()
        if not row or material_id(policy, {**json.loads(row[0]), 'id': identity}) != signature:
            return False
    return True

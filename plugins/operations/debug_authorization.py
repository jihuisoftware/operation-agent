"""Read one-run grants created by the authenticated, source-only debug endpoint."""
import json
import time

import psutil

from .modules import ACTION_MODULE
from .policy import local_day


def grant_id(batch):
    return 'debug-authorization:' + batch


def _scope_matches(store, db, grant):
    if grant.get('database') != str(store.path.resolve()):
        return False
    scope = grant.get('scope')
    if not scope:
        return store.scope is None
    if not store.scope or scope['business_id'] != store.scope['business_id'] or scope['topic_id'] != store.scope['id']:
        return False
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (scope['business_id'],)).fetchone()
    return bool(account and account[0] == scope['account'])


def _live_batch(db, grant, version, kind, policy):
    if grant['version'] != version or kind not in grant['actions'] or grant['day'] != local_day(policy):
        return False
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='debug_run'", (grant['batch'],)).fetchone()
    if not row:
        return False
    batch = json.loads(row[0])
    if batch['state'] != 'running' or batch.get('action_mode') not in {'execute_once', 'publish_once'}:
        return False
    lease = db.execute("SELECT 1 FROM leases WHERE id='account' AND token=? AND expires>?", (grant['batch'], time.time())).fetchone()
    if not lease:
        return False
    try:
        return psutil.Process(batch['pid']).create_time() == batch['process_started']
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def read_grant(store, db, identity, version, kind, policy):
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='debug_action_grant'", (identity,)).fetchone()
    if not row:
        return None
    grant = json.loads(row[0])
    if _scope_matches(store, db, grant) and _live_batch(db, grant, version, kind, policy):
        return grant
    return None


def current_grant(store, db, version, kind, policy):
    batch = getattr(store, 'debug_id', None)
    if not batch or batch != store.manual_run_id or batch != store.lease_token:
        return None
    run = db.execute('SELECT stage,slot FROM runs WHERE id=?', (store.current_run_id,)).fetchone()
    if not run or run['stage'] != ACTION_MODULE.get(kind) or not (run['slot'] == batch or run['slot'].startswith(batch + ':')):
        return None
    return read_grant(store, db, grant_id(batch), version, kind, policy)


def authorized(store, policy, kind):
    if not getattr(store, 'debug_id', None):
        return False
    with store.connection() as db:
        version = db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0]
        return bool(current_grant(store, db, version, kind, policy))


def allowed(store, policy, kind):
    return policy['allowed'][kind] or authorized(store, policy, kind)


def action_limit(store, policy, kind):
    limit = policy['limits'][kind]
    return min(limit, 1) if authorized(store, policy, kind) else limit


def model_policy(store, policy, kind):
    if not authorized(store, policy, kind):
        return policy
    return {**policy, 'allowed': {**policy['allowed'], kind: True},
            'limits': {**policy['limits'], kind: min(policy['limits'][kind], 1)}}


def reservation_policy(store, db, policy, action, version):
    action.pop('operator_republication', None)
    action.pop('debug_authorization', None)
    target = (action.get('content') or {}).get('kanban_target') if action['kind'] == 'publish' else None
    if target:
        from .execution.xhs_account import account_problem
        if not action.get('release_revision', action.get('human_review')):
            raise ValueError('看板稿件等待主题审核与排期')
        problem = account_problem(db, store.scope['business_id'], target, action['account_id'])
        if problem:
            raise ValueError(problem)
    grant = current_grant(store, db, version, action['kind'], policy)
    from .content_release import requires_review
    if action['kind'] == 'publish' and (requires_review(action) or getattr(store, 'debug_id', None)):
        from .content_release import authorization
        if not authorization(store, db, action, version, policy):
            raise ValueError('稿件尚未审核、未到发布时间或审核已失效')
        if not getattr(store, 'debug_id', None):
            return {**policy, 'allowed': {**policy['allowed'], 'publish': True}}
    if not grant:
        batch = getattr(store, 'debug_id', None)
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='debug_run'", (batch,)).fetchone() if batch else None
        mode = json.loads(row[0]).get('action_mode') if row else None
        if mode == 'execute_once' or (mode == 'publish_once' and action['kind'] == 'publish'):
            raise ValueError('本次快速实测授权已失效，请重新发起')
        return policy
    identity = grant_id(grant['batch'])
    count = db.execute("SELECT count(*) FROM actions WHERE kind=? AND json_extract(data,'$.debug_authorization')=?", (action['kind'], identity)).fetchone()[0]
    if count >= grant['max_per_kind']:
        raise ValueError('每种外部动作在本次快速实测中最多执行 1 次')
    action['debug_authorization'] = identity
    return {**policy, 'allowed': {**policy['allowed'], action['kind']: True}}


def dispatch_problem(store, db, data, version, policy):
    from .content_release import authorization, requires_review
    if requires_review(data) and not authorization(store, db, data, version, policy):
        if not data.get('release_revision', data.get('human_review')):
            return '这篇调试稿缺少人工审核记录，请在内容页重新送审并排期'
        return '稿件审核授权已失效或排期尚未到点，请核对当前稿件版本和排期'
    grant = data.get('debug_authorization')
    if grant and not read_grant(store, db, grant, version, data['kind'], policy):
        return '本次调试授权已失效，请按当前稿件的审核和排期重新发起'
    return ''


def may_dispatch(store, db, command, action, version, policy):
    if command['kind'] not in {'publish', 'interact'}:
        return True
    payload = json.loads(command['payload'])
    if command['kind'] == 'publish' and payload.get('operator_republication'):
        from .operator_republication import command_problem
        problem = command_problem(db, command, payload, policy) or dispatch_problem(store, db, payload, version, policy)
    else:
        problem = dispatch_problem(store, db, json.loads(action['data']), version, policy)
    if not problem:
        return True
    receipt = {'state': 'cancelled', 'error': problem, 'submitted': False, 'dispatch_state': 'not_started'}
    db.execute("UPDATE commands SET state='cancelled',result=? WHERE id=?", (json.dumps(receipt), command['id']))
    db.execute("UPDATE actions SET state='cancelled' WHERE id=?", (action['id'],))
    from .workspace_execution import sync_actions
    sync_actions(store, db)
    return False

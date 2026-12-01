"""Persist only the action scope explicitly requested by a quick live test."""
from fastapi import HTTPException

from plugins.operations.debug_authorization import grant_id
from plugins.operations.modules import ACTION_MODULE
from plugins.operations.policy import now_iso


def request_mode(body, task, mode, selected_tasks=None):
    value = body.get('external_actions')
    if value not in (None, 'execute_once') or (value and mode != 'quick'):
        raise HTTPException(400, '外部动作调试方式无效')
    external_kinds = set(ACTION_MODULE) - {'dm'}
    external = task in external_kinds or (task == 'pipeline' and (selected_tasks is None or bool(set(selected_tasks) & external_kinds)))
    if mode == 'quick' and external and value != 'execute_once':
        raise HTTPException(400, '快速实测会执行真实外部动作，请刷新调试页后点击真实执行按钮')
    if mode == 'quick' and selected_tasks is not None and not external:
        return 'not_requested'
    if mode == 'normal' and (task == 'publish' or (task == 'pipeline' and 'publish' in (selected_tasks or []))):
        return 'publish_once'
    return 'execute_once' if mode == 'quick' and external else 'standing_policy'


def create(store, data):
    if data.get('action_mode') not in {'execute_once', 'publish_once'}:
        return
    actions = sorted(set(data.get('selected_tasks', ACTION_MODULE)) & set(ACTION_MODULE)) if data['task'] == 'pipeline' else [data['task']]
    actions = [kind for kind in actions if kind != 'dm']
    if data['action_mode'] == 'publish_once':
        actions = ['publish']
    scope = ({'business_id': store.scope['business_id'], 'topic_id': store.scope['id'], 'account': store.scope['account']}
             if store.scope else None)
    grant = {'batch': data['id'], 'version': data['version'], 'day': data['day'], 'actions': actions,
             'max_per_kind': 1, 'created': now_iso(), 'scope': scope, 'database': str(store.path.resolve())}
    store.put('debug_action_grant', grant, grant_id(data['id']))
    store.event('debug_authorization', grant)

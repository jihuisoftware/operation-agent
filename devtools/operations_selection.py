"""Explicit batch selections; unselected business stages never acquire execution authority."""
from fastapi import HTTPException


def parse(body, task, mode):
    if 'tasks' not in body:
        return None
    from .operations_debug import TASKS
    tasks = body['tasks']
    if task != 'pipeline':
        raise HTTPException(400, '仅批次执行支持 tasks 列表')
    if not isinstance(tasks, list) or not tasks or any(not isinstance(value, str) or value not in TASKS for value in tasks):
        raise HTTPException(400, '请至少选择一个有效测试项目')
    if len(tasks) != len(set(tasks)):
        raise HTTPException(400, '测试项目不能重复')
    return [key for key in TASKS if key in tasks]


def require_selected(task, selected_tasks):
    if task == 'pipeline' and selected_tasks is None:
        raise HTTPException(400, '请选择本次执行项目；未携带勾选列表，任务未启动。请刷新调试页面后重试')


def bind_existing_content(store, data, policy):
    selected = data.get('selected_tasks')
    if selected is None or 'publish' not in selected or 'content' in selected:
        return
    from plugins.operations.outcomes import StageSkipped
    from plugins.operations.publication_plan import scheduled_release
    try:
        release = scheduled_release(store, human_only=True)
    except StageSkipped as exc:
        data['publish_skip_reason'] = str(exc)
        return
    data['content_id'] = data['reused_content_id'] = release['content_id']
    store.event('selected_existing_content', {'content_id': release['content_id'], 'reason':'选用已人工审核且到期的排期稿件'})


def diagnostic(store, data):
    if data.get('selected_tasks') is None or 'report' in data['selected_tasks']:
        return
    from plugins.operations.report import daily_report
    previous = getattr(store, 'debug_step', None)
    store.debug_step = None
    try:
        report = daily_report(store, data['day'])
        data['diagnostic_report'] = {'id': report['id'], 'purpose': '本次实测诊断摘要，不是额外执行业务日报步骤'}
        store.event('selection_diagnostic', data['diagnostic_report'])
    finally:
        store.debug_step = previous

"""Collect Xiaohongshu note text through the claimed card's embedded account worker."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from .execution_pause import ExecutionPaused
from .execution.search import SearchRequest
from .execution.xhs_account import account_target
from .embedded_notes import NoteUnavailable, check_target, embedded, read_note
from .execution.xhs_read import note_link, search_page, search_payload, search_results
from .kanban_scope import current_task, topics
from .outcomes import StageSkipped
from .policy import local_day
from .workspace_execution import check_running
from .workspaces import Workspaces, bind_scope


def guidance(session):
    from agent.delegation_context import owned_kanban_task
    if not owned_kanban_task():
        return ''
    return ('看板采集小红书笔记时使用 operations_kanban_collection，先用 topics 查业务和主题，'
            '只选卡片明确指定或可唯一确定的主题。用 search 传关键词或 read 传完整笔记链接。'
            '只走运营端内嵌账号，不要另开浏览器或调用通用网页提取。根据回执报告结果，'
            '遇到 blocked 请用 kanban_block 写明原因，保留已采集结果。')


def register(ctx):
    from tools.kanban_tools import _check_kanban_mode
    name = 'operations_kanban_collection'
    ctx.register_system_prompt_section('operations.kanban-collection', guidance)
    ctx.register_tool(name=name, toolset='kanban', handler=handle, check_fn=_check_kanban_mode, schema={
        'name': name, 'description': '通过运营端已登录的小红书按关键词或完整笔记链接读取标题和正文，保存到指定主题并回写当前卡片。',
        'parameters': {'type': 'object', 'required': ['action'], 'additionalProperties': False, 'properties': {
            'action': {'type': 'string', 'enum': ['topics', 'search', 'read']},
            'business_id': {'type': 'string'}, 'topic_id': {'type': 'string'},
            'keyword': {'type': 'string', 'maxLength': 120}, 'url': {'type': 'string'},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'default': 3}}}})


def collect(store, task, args, results, skipped=None):
    skipped = skipped if skipped is not None else []
    _, policy = store.policy()
    if not policy['enabled'] or policy['paused'] or not policy['modules']['research']:
        raise ValueError('请启用该主题的运营计划和资料采集模块，并确认计划已恢复')
    from .web_control import release_for_task
    release_for_task(store)
    check_running(store)
    if not store.online():
        raise ValueError('桌面执行器离线，请打开该业务的运营端内嵌窗口')
    with store.connection() as db:
        target = account_target(db, store.scope['business_id'])
        check_target(db, store, target, policy)
    check_running(store, web=True)
    access = dict(authorize=current_task, inventory="xiaohongshu_collection")
    discovery = None
    if args['action'] == 'search':
        request = SearchRequest(args.get("keyword"), args.get("limit", 3))
        search_url = search_page(request)
        try:
            response = embedded(store, policy, target, **access, **search_payload(request))
            urls = search_results(request, response)
            discovery = response.get('_collection')
        except ValueError as error:
            raise ValueError(f'小红书搜索整体不可用：{error}') from error
    elif args['action'] == 'read':
        urls, search_url = [args.get('url')], None
    else:
        raise ValueError('未知采集操作')
    for url in urls:
        try:
            results.append(read_note(store, policy, target, url, search_url, discovery=discovery,
                                     origin={"type": "kanban", "task_id": task}, **access))
        except NoteUnavailable as error:
            try:
                url = note_link(url)[0]
            except ValueError:
                pass
            skipped.append({'url': url, 'reason': str(error)})
            current_task()
            with store.connection() as db:
                store.write_event(db, 'source_attempt', {'day': local_day(policy), 'scope_topic': policy['topic'],
                                                         'url': url, 'state': 'unavailable', 'reason': str(error)})


def handle(args, **kwargs):
    task, directory = current_task(), Workspaces()
    if args['action'] == 'topics':
        return json.dumps(topics(directory), ensure_ascii=False)
    sources, skipped = [], []
    try:
        if not args.get('business_id') or not args.get('topic_id'):
            raise ValueError('请先选择卡片对应的业务和主题')
        store = directory.store(args['business_id'], args['topic_id'])
        with bind_scope(store.scope['business_id'], store.scope['id']):
            collect(store, task, args, sources, skipped)
        state = 'completed'
        if args['action'] == 'search' and not sources:
            detail = (f'搜索可用，但 {len(skipped)} 篇候选笔记均平台侧不可访问（300031），未采集'
                      if skipped else '小红书搜索没有匹配的笔记')
        elif args['action'] == 'read' and not sources and skipped:
            state, detail = 'blocked', skipped[0]['reason']
        else:
            detail = '采集完成'
            if skipped:
                detail += f'；跳过 {len(skipped)} 篇平台侧不可访问的笔记（300031）'
    except (ValueError, ExecutionPaused, StageSkipped) as error:
        state, detail = 'blocked', str(error)
    lines = [detail, *(f"{'已在本主题' if source['existing'] else '已保存'}：{source['title']} {source['url']}" for source in sources),
             *(f"跳过：{item['reason']} {item['url']}" for item in skipped)]
    links = {source['url']: source.pop('navigation') for source in sources}
    if links:
        receipt = store.put('kanban_note_links', {'account': store.scope['account'], 'links': links})
    from hermes_cli import kanban_db as kb
    board = Path(os.environ['HERMES_KANBAN_DB']).resolve(strict=True).as_uri() + '?mode=rw'
    with closing(sqlite3.connect(board, uri=True)) as db:
        db.row_factory = sqlite3.Row
        with kb.write_txn(db):
            current_task()
            comment = kb.add_comment(db, task, '运营采集', '\n'.join(lines))
            if links:
                kb._append_event(db, task, 'collection_receipt', {'comment': comment, 'receipt_id': receipt,
                                 'business_id': store.scope['business_id'], 'topic_id': store.scope['id']})
    return json.dumps({'state': state, 'detail': detail, 'sources': sources, 'skipped': skipped}, ensure_ascii=False)

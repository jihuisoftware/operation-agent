"""Collect Xiaohongshu note text through the claimed card's embedded account worker."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qsl, quote, urlencode, urlsplit
import uuid

from . import collection_ledger as ledger
from .collection_revisit import save_observation
from .execution_pause import ExecutionPaused
from .kanban_receipts import account_problem, account_target
from .kanban_scope import current_task, topics
from .outcomes import StageSkipped
from .policy import local_day, now_iso
from .source_documents import prepared
from .workspace_execution import check_running
from .workspaces import Workspaces, bind_scope

HOME = 'https://www.xiaohongshu.com'


class NoteUnavailable(ValueError):
    """One listing note is restricted by the platform; other candidates stay collectable."""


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


def note_link(value):
    parts = urlsplit(value if isinstance(value, str) else '')
    match = re.fullmatch(r'/(explore|search_result|discovery/item)/([a-fA-F0-9]{24})/?', parts.path)
    if parts.scheme != 'https' or parts.netloc.lower() != 'www.xiaohongshu.com' or not match:
        raise ValueError('请在内嵌小红书中打开笔记，复制完整笔记链接')
    note_id = match[2].lower()
    canonical = HOME + '/explore/' + note_id
    # Search issues its token for /search_result/<id>; replaying it as a bare /explore/<id>
    # loses the listing context and answers 300031. Keep the entry the card was listed under.
    path = '/search_result/' if match[1] == 'search_result' else '/explore/'
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in {'xsec_token', 'xsec_source'}])
    return canonical, HOME + path + note_id + ('?' + query if query else '')


def check_target(db, store, target, policy):
    problem = account_problem(db, store.scope['business_id'], target, policy['account_id'])
    if problem:
        raise ValueError(problem)
    if not target['identity']:
        raise ValueError('请先在运营端内嵌窗口确认业务绑定的小红书账号')


def embedded(store, policy, target, **payload):
    from .workflow import browser
    current_task()
    ledger.check(store, policy)
    check_running(store, web=True)
    if not store.online():
        raise ValueError('桌面执行器离线，请打开该业务的运营端内嵌窗口')
    with store.connection() as db:
        check_target(db, store, target, policy)
    result = browser(store, 'account', {'readonly_inventory': 'xiaohongshu_collection',
                                        'account_id': target['identity'], **payload})
    if result.get('account_id') != target['identity']:
        raise ValueError('网页回执账号与业务绑定账号不一致')
    return result


def read_note(store, policy, target, task, value, fallback_url=None):
    url, navigation = note_link(value)
    day, token = local_day(policy), uuid.uuid4().hex
    with store.connection() as db:
        row = db.execute("SELECT o.id,json_extract(o.data,'$.title'),u.source_id FROM collection_urls u "
                         "LEFT JOIN objects o ON o.id=u.source_id AND o.kind='source' "
                         "WHERE u.topic=ops_topic_key(?) AND u.url=?", (policy['topic'], url)).fetchone()
    if row and row[0]:
        return {'id': row[0], 'title': row[1], 'url': url, 'navigation': navigation, 'existing': True}
    attempt = ledger.reserve(store, policy, day, url, claim=token, expected_source=row[2] if row else None)
    if attempt is None:
        raise ValueError('当日额度、单条重试次数已用完或同一笔记正在采集')
    try:
        page = embedded(store, policy, target, operation='read', url=navigation,
                        **({'fallback_url': fallback_url} if fallback_url else {}))
        if page.get('state') == 'unavailable':
            raise NoteUnavailable(str(page.get('reason') or '这篇小红书笔记当前不可访问（300031）'))
        if note_link(page.get('url'))[0] != url or not isinstance(page.get('text'), str) or not page['text'].strip():
            raise ValueError('未在指定笔记取得可保存的正文')
        title = str(page.get('title') or page['text'].splitlines()[0])[:240]
        document = prepared(page['text'])
        identity = hashlib.sha256(f'{day}:{url}'.encode()).hexdigest()
        record = {**document, 'day': day, 'scope_topic': policy['topic'], 'url': url, 'title': title,
                  'collected_at': now_iso(), 'state': 'read', 'summary': '', 'attempts': attempt,
                  'origins': [{'type': 'kanban', 'task_id': task, 'seen': day}], 'images': [], 'read_outcome': 'new'}
        current_task()
        check_running(store, web=True)
        with store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            ledger.check_persisted(db, policy)
            check_target(db, store, target, policy)
            if not ledger.release_read(db, policy['topic'], url, token):
                raise ValueError('采集读取租约已变化')
            duplicate = db.execute('SELECT source_id FROM collection_fingerprints WHERE topic=ops_topic_key(?) AND digest=?',
                                   (policy['topic'], document['fingerprint'])).fetchone()
            record.update(is_new=not duplicate, previous_source_id=duplicate[0] if duplicate else None)
            identity=ledger.source_key(db,identity)
            ledger.write(store, db, 'source', identity, record)
            save_observation(db, record, identity, 0)
            store.write_event(db, 'source_attempt', {'day': day, 'scope_topic': policy['topic'], 'url': url,
                              'attempt': attempt, 'state': 'read', 'source_id': identity, 'duplicate_of': record['previous_source_id']})
        return {'id': identity, 'url': url, 'title': title, 'navigation': navigation, 'existing': False}
    finally:
        with store.connection() as db:
            ledger.release_read(db, policy['topic'], url, token)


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
    if args['action'] == 'search':
        keyword, limit = args.get('keyword'), args.get('limit', 3)
        if not isinstance(keyword, str) or not 0 < len(keyword.strip()) <= 120 or type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError('请输入 1 至 120 字的关键词和 1 至 5 条笔记的数量')
        search_url = f'{HOME}/search_result?keyword={quote(keyword.strip())}'
        try:
            response = embedded(store, policy, target, operation='search', keyword=keyword.strip(), limit=limit)
        except ValueError as error:
            # A search-page/readiness failure is a retrieval outage, distinct from one restricted note.
            raise ValueError(f'小红书搜索整体不可用：{error}') from error
        urls = response.get('urls')
        if not isinstance(urls, list):
            raise ValueError('小红书搜索整体不可用：内嵌窗口没有返回可核对的搜索结果')
        urls = urls[:limit]
    elif args['action'] == 'read':
        urls, search_url = [args.get('url')], None
    else:
        raise ValueError('未知采集操作')
    for url in urls:
        try:
            results.append(read_note(store, policy, target, task, url, search_url))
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

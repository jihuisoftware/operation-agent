"""Private workspace endpoints; Profile binding is supplied by the host."""
import json
import sqlite3
from contextlib import asynccontextmanager, nullcontext
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..workspaces import ACTIVE_SCOPE, Workspaces
from ..storage_locks import busy, poll_wait

router = APIRouter()


async def scope_dependency(request: Request):
    try:
        with poll_wait() if request.url.path.endswith('/worker/poll') else nullcontext():
            async with request_scope(request) as directory:
                yield directory
    except sqlite3.OperationalError as exc:
        if not busy(exc):
            raise
        raise HTTPException(503, '运营数据库暂时繁忙，请稍后刷新执行记录；不要重复提交执行请求。', headers={'Retry-After': '1'}) from exc


def _resolve_scope(path: str, method: str, business: str | None, topic: str | None) -> tuple[Workspaces, tuple[str, str] | None]:
    try:
        directory = Workspaces()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not business and not topic and path.endswith((
        '/assistant/business-chat', '/assistant/business-history', '/assistant/business-profile',
        '/assistant/portrait', '/assistant/cards', '/assistant/prepare', '/workspaces',
        '/workspaces/trash', '/workspaces/folder-choice', '/workspaces/summary', '/workspaces/phone-control',
        '/workspaces/transfer-checks',
        '/workspaces/worker/poll', '/workspaces/selection', '/workspaces/pull-platforms', '/workspaces/worker/revalidate',
    )):
        return directory, None
    try:
        scope = directory.resolve(business, topic)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    if (scope['archived'] or scope['business_archived']) and method not in {'GET', 'HEAD'} and not path.endswith((
        '/workspaces', '/workspaces/worker/poll', '/workspaces/selection', '/workspaces/pull-platforms', '/resolve',
    )):
        raise HTTPException(409, '已归档内容为只读')
    return directory, (scope['business_id'], scope['id'])


@asynccontextmanager
async def request_scope(request: Request):
    if '/usage/' in request.url.path:
        yield
        return
    # SQLite can wait for a writer. Keep the gateway loop available for tickets,
    # but bind and reset the scope in the request's own context.
    directory, scope = await run_in_threadpool(
        _resolve_scope, request.url.path, request.method,
        request.query_params.get('business_id'), request.query_params.get('topic_id'),
    )
    # FastAPI can reuse this request's checked directory for polling and acknowledgments.
    # No open SQLite handle or account snapshot crosses the thread boundary.
    if scope is None:
        yield directory
        return
    token = ACTIVE_SCOPE.set(scope)
    try:
        yield directory
    finally:
        ACTIVE_SCOPE.reset(token)


@router.get('/workspaces')
def catalog():
    from ..business_run import stop_receipt
    from ..manual_platforms import pages
    directory = Workspaces()
    from ..business_assistant import KEY
    result=directory.catalog()
    with directory.connection() as db:
        saved = db.execute("SELECT data FROM preferences WHERE id='pull_platforms'").fetchone()
        result['pull_platforms'] = json.loads(saved[0]) if saved else None
        for account in result['accounts']:
            account['manual_platforms'] = pages(db, account['id'])
        profiles={row[0]:json.loads(row[1]) for row in db.execute(
            "SELECT business_id,data FROM resources WHERE kind='operator_setting' AND id=?",(KEY,)
        )}
        transfers = {r[0]: {"total": r[1], "pending": r[2]} for r in db.execute(
            "SELECT business,count(*),sum(state='pending') FROM transfer_effects GROUP BY business")}
    for item in result['businesses']:
        if item['id'] in transfers:
            item['transfer_checks'] = transfers[item['id']]
        if item['id'] in profiles:
            item['assistant']=profiles[item['id']]
    return {**result, 'last_stop': stop_receipt(directory)}


@router.put('/workspaces/pull-platforms')
def save_pull_platforms(body: dict):
    """A manual inbox preference, independent of the active topic's authorization."""
    from ..site_notifications import validate_selection
    platforms = body.get('platforms')
    with Workspaces().connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not validate_selection(db, platforms):
            raise HTTPException(400, '接收平台选择无效')
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('pull_platforms',?)", (json.dumps(platforms),))
    return {'pull_platforms': platforms}


@router.put('/workspaces/selection')
def selection(body: dict):
    from ..search_lesson_access import deselect
    directory = Workspaces()
    try:
        scope = directory.resolve(body['business_id'], body['topic_id'])
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(404, str(exc)) from exc
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        deselect(db, scope["id"])
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('selection',?)", (json.dumps({'business_id': scope['business_id'], 'topic_id': scope['id']}),))
    return {'ok': True}


@router.post('/workspaces')
def manage(body: dict):
    directory = Workspaces()
    try:
        action = body.get('action')
        if action in ('add_platform', 'remove_platform', 'use_platform_home'):
            from ..manual_platforms import change
            scope = ACTIVE_SCOPE.get()
            if scope and body.get('business_id') != scope[0]:
                raise ValueError('当前业务已变化，请刷新后重试')
            return change(directory, body)
        if action == 'create' and not body.get('business_id'):
            from ..business_folders import create
            return create(directory, body)
        if action == 'create':
            return directory.create(body.get('name', ''), business=body.get('business_id'), category=body.get('category', ''), copy_topic=body.get('copy_topic'))
        if action == 'rename':
            directory.rename(body['kind'], body['id'], body['name'])
        elif action in {'archive', 'pause', 'resume'}:
            directory.update_state(body['kind'], body.get('id'), action, expected_epoch=body.get('expected_epoch'))
        elif action == 'link_account':
            from ..workspace_execution import link_account
            link_account(directory, body['business_id'], body['account_id'])
        else:
            raise ValueError('未知业务管理操作')
        return directory.catalog()
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/workspaces/transfer-checks')
def transfer_checks(body: dict):
    from ..portable_effects import review
    from .request_errors import checked
    scope = ACTIVE_SCOPE.get()
    if scope and scope[0] != body.get("business"):
        raise HTTPException(400, "当前业务已变化，请重新选择")
    return checked(lambda: review(Workspaces(), body))


@router.get('/workspaces/trash')
def trash():
    from ..recycle import listing, expire
    directory=Workspaces()
    expire(directory)
    return listing(directory)


@router.post('/workspaces/trash')
def trash_action(body:dict, request:Request):
    from ..recycle import change
    try:
        for key in ('business_id','topic_id'):
            if key in request.query_params:
                body.setdefault(key,request.query_params[key])
            if key in request.query_params and request.query_params[key]!=body.get(key):
                raise ValueError('删除对象与当前业务或主题不一致')
        return change(Workspaces(),body)
    except (ValueError,KeyError,OSError) as exc:
        raise HTTPException(409,str(exc)) from exc


@router.get('/workspaces/summary')
def summary():
    from ..topic_summary import summary as workspace_summary
    return workspace_summary(Workspaces())


@router.post('/workspaces/phone-control')
def phone_control(body: dict):
    from ..phone_control import control
    from .request_errors import checked
    return checked(lambda: control(Workspaces(), body))


@router.post('/workspaces/worker/poll')
def poll_account(body: dict, directory: Workspaces = Depends(scope_dependency)):
    account, worker = body.get('account_id'), body.get('worker')
    if not isinstance(worker, str) or not 1 <= len(worker) <= 128:
        raise HTTPException(400, '执行器标识无效')
    from ..workspace_broker import UnknownAccount, poll
    from ..execution import carryover_drafts
    from ..web_control import validate_intent
    try:
        intent = validate_intent(body.get('takeover'))
        return poll(directory, account, worker, body.get('busy') is True, takeover=intent,
                    wake_only=body.get('wake_only') is True, notify=body.get('operator_notices') is True,
                    notice_ack=body.get('notice_ack'), carryover=body.get('carryover_notices') is True,
                    carryover_inbox=body.get('carryover_inbox') is True,
                    carryover_drafts=carryover_drafts.protocol(body),
                    site_editor_protocol=body.get("site_editor_protocol"),
                    site_publish_protocol=body.get("site_publish_protocol"),
                    site_reply_protocol=body.get("site_reply_protocol"),
                    read_protocol=body.get('read_protocol'),
                    write_protocol=body.get('write_protocol'), web_protocol=body.get('web_protocol'))
    except UnknownAccount as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get('/workspaces/references/{topic_id}')
def reference_catalog(topic_id: str):
    from ..store import Store
    current = Store()
    try:
        original = current.workspace.store(current.scope['business_id'], topic_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {'items': [{'id': r['id'], 'title': r.get('title', ''), 'summary': r.get('summary', ''), 'url': r.get('url', '')} for r in original.objects('source') if r.get('text')][:100]}


@router.post('/workspaces/reference')
def reference(body: dict):
    from ..store import Store
    from ..workspace_topics import reference_source
    try:
        return reference_source(Store(), body['source_topic_id'], body['source_id'])
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/workspaces/transfer-inbox')
def transfer_inbox(body: dict):
    from ..store import Store
    from ..workspace_inbox import transfer
    try:
        return transfer(Store(), body)
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/workspaces/worker/revalidate')
def revalidate_account(body: dict):
    from ..wake_revalidation import revalidate
    try:
        return revalidate(Workspaces(), body)
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/workspaces/search-lesson')
def search_lesson(request: Request, body: dict):
    from ..search_lessons import request as handle
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请先选择搜索示范所属的业务和主题")
    return checked(lambda: handle(Store(), body))


@router.post('/workspaces/phone-draft')
def phone_draft(request: Request, body: dict):
    from ..phone_drafts import handle
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请选择需要预览稿件的业务和主题")
    return checked(lambda: handle(Store(), body))


@router.post('/workspaces/phone-metrics')
def phone_metrics(request: Request, body: dict):
    from ..execution.phone_metrics import handle
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请选择手机读数所属的业务和主题")
    return checked(lambda: handle(Store(), body))


@router.post('/workspaces/phone-articles')
def phone_articles(request: Request, body: dict):
    from ..phone_articles import handle
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请选择手机文章所属的业务和主题")
    return checked(lambda: handle(Store(), body))


@router.post('/workspaces/phone-lesson')
def phone_lesson(request: Request, body: dict):
    from ..phone_lessons import handle
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请先选择手机示范所属的业务和主题")
    return checked(lambda: handle(Store(), body))


@router.get('/workspaces/search-lessons')
def search_lessons(request: Request):
    from ..search_lessons import catalog as lessons
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请先选择搜索技能所属的业务和主题")
    return checked(lambda: lessons(Store()))


@router.post('/workspaces/search-lessons')
def search_lesson_access(request: Request, body: dict):
    from ..search_lesson_access import change
    from ..store import Store
    from .request_errors import checked

    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请先选择搜索技能所属的业务和主题")
    return checked(lambda: change(Store(), body))

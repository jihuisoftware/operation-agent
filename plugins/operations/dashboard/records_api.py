"""Workspace overview, operational records, actions and reports."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from .. import service
from ..store import Store
from .request_errors import checked

router = APIRouter()


@router.get("/state")
def state():
    return Store().snapshot()


@router.get("/overview")
def read_overview():
    from plugins.operations.overview import overview
    return overview(Store())


@router.get("/overview/model-usage")
def model_usage(day: str):
    from datetime import date
    from ..task_consumption import by_role
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "请选择有效的运营日期") from None
    if parsed.isoformat() != day:
        raise HTTPException(400, "请选择有效的运营日期")
    return checked(lambda: by_role(Store(), day))


@router.get("/execution-quality")
def execution_quality(day: str = ""):
    from ..execution.quality import report
    return checked(lambda: report(Store(), day))


@router.get('/organized-sources')
def organized_sources(q: str = '', category: str = '', cursor: int = 0):
    from plugins.operations.organization_catalog import catalog
    if len(q) > 200 or len(category) > 30 or cursor < 0:
        raise HTTPException(400, '筛选条件无效')
    return checked(lambda: catalog(Store(), q, category, cursor))


@router.post("/records/{kind}")
def record(kind: str, body: dict):
    if kind not in {"task", "metric", "content"}:
        raise HTTPException(400, "不支持的记录类型")
    if not body or len(str(body)) > 50000:
        raise HTTPException(400, "记录内容为空或过长")
    return {"id": checked(lambda: service.add_record(Store(), kind, body))}


@router.post("/actions/{identity}/{operation}")
def manage_action(identity: str, operation: str, body: dict | None = None):
    from ..execution import layout_holds, lost_window, phone_metrics, publication_metrics
    from ..execution.action_revisions import expected
    store = Store()
    # Older retry/cancel clients send no body. Check revisions only when supplied.
    body = body or {}
    handlers = {
        "stop-preparation": lambda: lost_window.stop(store, identity, body),
        "resume-comments": lambda: layout_holds.resume(store, identity, "comment", body),
        "resume-publishing": lambda: layout_holds.resume(store, identity, "publish", body),
        "withdraw-sample": lambda: phone_metrics.withdraw(store, identity, body),
        "sample": lambda: publication_metrics.request(store, identity, body),
        "resolve": lambda: service.resolve_action(store, identity, body["state"], body["evidence"],
                                                 expected=expected(store, body)),
        "retry": lambda: service.retry_action(store, identity, expected=expected(store, body)),
        "cancel": lambda: service.cancel_action(store, identity, expected=expected(store, body)),
    }
    if operation not in handlers:
        raise HTTPException(400, "不支持的操作")
    return {"result": checked(handlers[operation])}


@router.get("/reports/{day}")
def report(day: str):
    store = Store()
    reports = store.objects("report", day)
    record = next((r for r in reports if r['id']=='report:'+day),reports[0] if reports else None)
    if not record:
        raise HTTPException(404, "日报尚未生成")
    from ..daily_receipts import markdown
    with store.connection() as db:
        return PlainTextResponse(markdown(db,record,record["markdown"]), media_type="text/markdown")


@router.get('/attention/{kind}')
def attention_items(kind: str, before: int = 0, day: str = '', record: str = '', inbox_before: int = 0):
    from ..attention import listing
    return checked(lambda: listing(Store(), kind, before, day, record, inbox_before=inbox_before))


@router.post('/attention/inbox/handled')
def handle_inbox(body: dict):
    from ..attention import handle_inbox as handle
    from .request_errors import checked_resource
    return checked_resource(lambda: handle(Store(), body['id']))

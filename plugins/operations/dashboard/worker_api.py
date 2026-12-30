"""Desktop worker commands, takeover and platform observations."""
import json

from fastapi import APIRouter, Depends, HTTPException

from ..store import Store
from ..workspaces import ACTIVE_SCOPE, Workspaces
from .request_errors import checked
from .workspace_api import scope_dependency

router = APIRouter()


@router.post("/worker/poll")
def poll(body: dict, directory: Workspaces = Depends(scope_dependency)):
    from ..review_queue import is_review_notice
    worker = str(body.get("worker", ""))
    if not 1 <= len(worker) <= 128:
        raise HTTPException(400, "执行者标识无效")
    store = directory.store(*ACTIVE_SCOPE.get())
    from plugins.operations.web_control import state as control_state, validate_intent
    intent = checked(lambda: validate_intent(body.get('takeover')))
    command = store.claim(worker, busy=body.get('busy') is True, takeover=intent,
                          wake_only=body.get('wake_only') is True, web_protocol=body.get('web_protocol'))
    with store.connection() as db:
        report = db.execute("SELECT id, json_extract(data,'$.day') AS day FROM objects WHERE kind='report' ORDER BY created DESC LIMIT 1").fetchone()
        notices = [dict(r) for r in db.execute("SELECT id,data FROM events WHERE kind='publication_notice' ORDER BY id DESC LIMIT 10")]
        control = control_state(store, db, worker)
        from plugins.operations.batch_cancellation import worker_commands
        cancellations = worker_commands(db, worker)
    from plugins.operations.execution_pause import dispatch_block
    return {"command": command, 'cancel_commands': cancellations, "execution_block": dispatch_block(store), 'takeover': control, "latest_report": dict(report) if report else None,
            'publication_notices': [{**event, 'id': n['id']} for n in notices
                                    if is_review_notice(event := json.loads(n['data']))]}


@router.post("/worker/login-check")
def task_login_check(body: dict):
    from ..login_history import task_check
    return checked(lambda: task_check(Store(), body))


@router.post("/worker/notification-items")
def notification_items(body: dict):
    from ..notification_intake import save_tab
    return checked(lambda: save_tab(Store(), body))


@router.post("/worker/ack")
def ack(body: dict, directory: Workspaces = Depends(scope_dependency)):
    checked(lambda: directory.store(*ACTIVE_SCOPE.get()).acknowledge(
        body["id"], body["worker"], body["result"],
        read_attempt=body.get("read_attempt"), write_attempt=body.get("write_attempt")))
    return {"ok": True}


@router.post('/worker/takeover')
def web_takeover(body: dict):
    from plugins.operations.readiness import takeover
    return checked(lambda: takeover(Store(), body.get('worker'), body.get('active')))


@router.post('/worker/takeover-if-idle')
def take_idle_browser(body: dict):
    from plugins.operations.readiness import takeover
    return checked(lambda: takeover(Store(), body.get('worker'), True, only_if_idle=True))


@router.get("/platforms")
def platforms(worker: str | None = None):
    from plugins.operations.login_status import catalog
    return catalog(Store(), worker)


@router.get("/platforms/login-history")
def login_history(platform: str | None = None, before: int | None = None):
    from ..login_history import history
    return checked(lambda: history(Store(), platform, before))


@router.post("/platforms/observe")
def platform_observation(body: dict):
    from plugins.operations.login_status import observe
    store = Store()
    result = checked(lambda: observe(store, body))
    from plugins.operations.readiness import refresh
    refresh(store)
    return result


@router.post('/worker/submit-permit')
def submit_permit(body: dict):
    from ..business_run import permit_submit
    store = Store()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        permit = checked(lambda: permit_submit(store, db, body['id'], body['worker'], body['epoch'],
                                               write_attempt=body.get("write_attempt"),
                                               comment_baseline=body.get("comment_baseline")))
    return {'ok': True, **({"permit": permit} if permit else {})}

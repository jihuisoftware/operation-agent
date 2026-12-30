"""Private browser evidence endpoints; the host binds the owning Profile."""
import json
from fastapi import APIRouter, HTTPException
from plugins.operations.store import Store
from plugins.operations import browser_evidence
from plugins.operations.publication_images import verify_images

router = APIRouter()


@router.post('/worker/interrupted')
def interrupted(body: dict):
    from ..sleep_receipts import accept
    return checked(lambda: accept(Store(), body))


def checked(fn):
    from ..batch_cancellation import BatchCancelled
    from ..execution_pause import ExecutionPaused
    try:
        return fn()
    except (BatchCancelled, ExecutionPaused) as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/worker/steps')
def record_step(body: dict):
    return checked(lambda: browser_evidence.record_step(Store(), body['command_id'], body['worker'],
                   {k: v for k, v in body.items() if k not in {'command_id', 'worker'}}))


@router.post('/worker/publish-decision')
def publish_decision(body: dict):
    from ..publish_decision import choose
    return checked(lambda: choose(Store(), body))


@router.post('/worker/verify-images')
def images(body: dict):
    return checked(lambda: verify_images(Store(), body['command_id'], body['worker'], body['urls']))


@router.get('/actions/{identity}/steps')
def steps(identity: str):
    return {'steps': checked(lambda: browser_evidence.steps(Store(), identity))}


@router.get('/browser-evidence/{identity}')
def evidence(identity: str):
    with Store().connection() as db:
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='browser_evidence'", (identity,)).fetchone()
    if not row:
        raise HTTPException(404, '截图不存在')
    return json.loads(row[0])


@router.get('/actions/{identity}/detail')
def action_detail(identity: str):
    from plugins.operations.action_details import detail
    return checked(lambda: detail(Store(), identity))


@router.post('/actions/{identity}/check')
def check_action(identity: str):
    from plugins.operations.review_queue import request_check
    return checked(lambda: request_check(Store(), identity))


@router.get('/actions/{identity}/snapshot/images/{asset_id}')
def snapshot_image(identity: str, asset_id: str):
    from plugins.operations.publication_snapshot import image
    return checked(lambda: image(Store(), identity, asset_id))


@router.get('/actions/{identity}/diagnostic')
def export_diagnostic(identity: str):
    from plugins.operations.evidence_storage import diagnostic
    return checked(lambda: diagnostic(Store(), identity))


@router.get('/evidence-storage')
def storage_status():
    from plugins.operations.evidence_storage import statistics
    return statistics(Store())


@router.put('/evidence-storage')
def storage_settings(body: dict):
    from plugins.operations.evidence_storage import configure
    return checked(lambda: configure(Store(), body))


@router.post('/evidence-storage/backup')
def backup_evidence():
    from ..portable import local_copy
    return checked(lambda:local_copy(Store()))


@router.get('/evidence-storage/estimate')
def estimate_evidence():
    from plugins.operations.evidence_storage import estimate
    return checked(lambda: estimate(Store()))


@router.post('/evidence-storage/cleanup')
def cleanup_evidence(body: dict | None = None):
    from plugins.operations.evidence_storage import cleanup
    if not body or not isinstance(body.get("token"),str):
        raise HTTPException(400,'请先查看清理预览')
    return checked(lambda: cleanup(Store(),token=body['token']))


@router.post('/worker/message-review-check')
def message_review_check(body: dict):
    from ..message_review import check_execution
    return checked(lambda: check_execution(Store(), body['command_id'], body['worker'], body.get('submitting') is True,
                                           write_attempt=body.get("write_attempt"), step=body.get("step")))


@router.post('/worker/web-resolve')
def web_resolve(body: dict):
    from ..web_automation import resolve
    return checked(lambda: resolve(Store(), body))


@router.post('/worker/web-observe')
def web_observe(body: dict):
    from ..web_automation import observe
    return checked(lambda: observe(Store(), body))


@router.get('/web-experience')
def web_experience():
    from ..web_automation import report
    return checked(lambda: report(Store()))


@router.post('/web-experience')
def update_web_experience(body: dict):
    from ..web_automation import manage
    return checked(lambda: manage(Store(), body))


@router.post('/worker/web-check')
def web_check(body: dict):
    from ..web_automation import manual_context
    return checked(lambda: manual_context(Store(), body, local=body.get("local") is True))


@router.post('/worker/draft-lesson')
def draft_lesson(body: dict, business_id: str, topic_id: str):
    from ..web_draft_lessons import handle
    return _lesson(handle, body, business_id, topic_id)


@router.post('/worker/notification-lesson')
def notification_lesson(body: dict, business_id: str, topic_id: str):
    from ..web_notification_lessons import handle
    return _lesson(handle, body, business_id, topic_id)


def _lesson(handle, body, business_id, topic_id):
    store = Store()
    if (store.scope["business_id"], store.scope["id"]) != (business_id, topic_id):
        raise HTTPException(400, "请选择教学所属的业务和主题")
    return checked(lambda: handle(store, body))


@router.post('/worker/web-plan')
def web_plan(body: dict):
    from ..web_automation import plan
    return checked(lambda: plan(Store(), body))


@router.post('/worker/web-plan-result')
def web_plan_result(body: dict):
    from ..web_automation import remember_plan
    return checked(lambda: remember_plan(Store(), body))


@router.get('/web-activity')
def web_activity():
    from ..web_activity import recent
    return checked(lambda: recent(Store()))


@router.get('/platforms/task-checks')
def platform_task_checks():
    from ..platform_checks import report
    return checked(lambda: report(Store()))


@router.post('/worker/site-check')
def site_check(body: dict):
    from ..site_notifications import check
    return checked(lambda: check(Store(), body))


@router.post('/worker/site-publication/prepare')
def site_publication_media(body: dict):
    from .request_errors import checked_resource
    from ..site_publications import prepare
    return checked_resource(lambda: prepare(Store(), body))


@router.post('/worker/site-publication/check')
def site_publication_check(body: dict):
    from .request_errors import checked_resource
    from ..site_publications import check
    return checked_resource(lambda: check(Store(), body))

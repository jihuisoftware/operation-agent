"""Private human review and per-manuscript publication scheduling."""
from fastapi import APIRouter, HTTPException

from ..store import Store
from .. import content_release, publication_measurements
from .request_errors import checked_resource

router = APIRouter(prefix='/content')


@router.get('/declined')
def declined(page: int = 1):
    from ..creative_decisions import listing
    return checked_resource(lambda: listing(Store(), page))


@router.post('/{identity}/decision')
def decision(identity: str, body: dict):
    from ..creative_decisions import change
    return checked_resource(lambda: change(Store(), identity, body))


@router.get('/editor-options')
def options(draft_id: str = "", from_content: str = "", from_revision: str = ""):
    from ..writing_drafts import editor_choices
    return checked_resource(lambda: editor_choices(Store(), draft_id, from_content, from_revision))


@router.post('/{identity}/generate-cover')
def generate_cover(identity: str, body: dict):
    from ..designer_apply import fill_missing
    return checked_resource(lambda: fill_missing(Store(), identity, body))


@router.post('/{identity}/versions')
def save_version(identity: str, body: dict):
    from ..content_versions import create
    try:
        return create(Store(), identity, body)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/{identity}/source-refresh')
def refresh_sources(identity: str, body: dict):
    from ..source_refresh import handle
    return checked_resource(lambda: handle(Store(), identity, body))


@router.get('/{identity}/details')
def details(identity: str):
    from ..content_library import detail
    try:
        return detail(Store(), identity)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get('/publications/{identity}/metrics')
def measurements(identity: str):
    return checked_resource(lambda: publication_measurements.catalog(Store(), identity))


@router.post('/publications/{identity}/metrics')
def record_measurement(identity: str, body: dict):
    return checked_resource(lambda: publication_measurements.save(Store(), identity, body))


@router.post('/publications/{identity}/metrics/check')
def check_measurement(identity: str, body: dict):
    return checked_resource(lambda: publication_measurements.check(Store(), identity, body))


@router.post('/publications/{identity}/metrics/evidence')
def reading_evidence(identity: str, body: dict):
    from ..measurement_evidence import publication
    return checked_resource(lambda: publication(Store(), identity, body))


@router.get('/publications/{identity}')
def publication(identity: str):
    from ..content_library import detail
    try:
        return detail(Store(), identity, publication=True)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post('/generate')
def generate(body: dict):
    from ..content_runs import generate as create
    try:
        return create(Store(), body)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/{identity}/approve')
def approve(identity: str, body: dict):
    try:
        store = Store()
        from ..runtime import ensure_schedule
        ensure_schedule(store)
        return content_release.review(store, identity, {"confirmed_assets": {}, **body}, from_card=True)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/{identity}/cancel-schedule')
def cancel(identity: str, body: dict):
    try:
        return content_release.cancel(Store(), identity, body['expected_revision'])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/{identity}/reschedule')
def reschedule(identity: str, body: dict):
    from ..manual_schedule import change
    return checked_resource(lambda: change(Store(), identity, body))


@router.post('/{identity}/publish-now')
def publish_now(identity: str, body: dict):
    from ..manual_schedule import publish_now as dispatch
    return checked_resource(lambda: dispatch(Store(), identity, body))


@router.get('/{identity}/distribution')
def distribution(identity: str):
    from ..site_publications import catalog
    return checked_resource(lambda: catalog(Store(), identity))


@router.post('/{identity}/distribution')
def distribute(identity: str, body: dict):
    from ..site_publications import change
    return checked_resource(lambda: change(Store(), identity, body))


@router.post('/{identity}/distribution/approval-status')
def approval_status(identity: str, body: dict):
    from ..site_approval_receipts import status
    return checked_resource(lambda: status(Store(), identity, body))


@router.get('/distribution')
def distributions(status: str = "all", site: str = "", page: int = 1):
    from ..site_history import listing
    return checked_resource(lambda: listing(Store(), status=status, site=site, page=page))

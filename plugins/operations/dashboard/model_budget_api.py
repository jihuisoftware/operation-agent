"""Profile-wide budget settings behind the existing private plugin scope."""
from fastapi import APIRouter, HTTPException, Query

from ..model_budget_settings import read, read_topic, save, save_topic
from ..store import Store

router = APIRouter()


@router.get('/model-budget/receipts')
def budget_receipts(business_id: str = Query(min_length=1), topic_id: str = Query(min_length=1),
                    day: str | None = None, page: int = 0):
    from ..model_budget_review import report
    from .request_errors import checked
    return checked(lambda: report(Store(), day, page))


@router.post('/model-budget/receipts')
def reconcile_receipt(body: dict, business_id: str = Query(min_length=1), topic_id: str = Query(min_length=1)):
    from ..model_budget_review import recheck
    from .request_errors import checked
    return checked(lambda: recheck(Store(), body))


@router.get('/model-budget')
def read_budget():
    return read(Store())


@router.put('/model-budget')
def save_budget(body: dict):
    try:
        return save(Store(), body)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get('/model-budget/topic')
def read_topic_budget(business_id: str = Query(min_length=1), topic_id: str = Query(min_length=1)):
    return read_topic(Store())


@router.put('/model-budget/topic')
def save_topic_budget(body: dict, business_id: str = Query(min_length=1), topic_id: str = Query(min_length=1)):
    try:
        return save_topic(Store(), body)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc

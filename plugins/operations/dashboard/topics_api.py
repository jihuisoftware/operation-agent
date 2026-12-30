"""Explicit topic regeneration stays behind the shared authenticated workspace scope."""
from fastapi import APIRouter

from .request_errors import checked, checked_resource
from .. import topic_feedback
from ..store import Store
from ..topic_runs import run

router = APIRouter(prefix='/topics')


@router.post('/generate')
def generate(body: dict):
    return checked(lambda: run(Store(), body))


@router.get("")
def topics_catalog():
    from ..training.proposals import catalog
    return checked(lambda: catalog(Store()))


@router.post("/training")
def preview_training(body: dict):
    from ..training.proposals import preview
    return checked_resource(lambda: preview(Store(), body))


@router.get("/feedback")
def feedback_catalog():
    return checked_resource(lambda: topic_feedback.catalog(Store()))


@router.post("/feedback")
def feedback_change(body: dict):
    return checked_resource(lambda: topic_feedback.change(Store(), body))


@router.post("/select")
def select_topic(body: dict):
    from plugins.operations.topics import select
    return checked(lambda: select(Store(), body))

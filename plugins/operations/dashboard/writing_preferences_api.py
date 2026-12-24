"""Authenticated writing preferences for the selected topic and platform."""
from fastapi import APIRouter, HTTPException

from .. import writing_learning, writing_preferences
from ..model_errors import ModelServiceUnavailable
from ..store import Store
from .request_errors import checked_resource

router = APIRouter(prefix='/writing-preferences')


@router.get('')
def read(platform: str = 'xiaohongshu', article: str | None = None):
    return checked_resource(lambda: writing_preferences.catalog(Store(), platform, article))


@router.put('')
def save(body: dict):
    return checked_resource(lambda: writing_preferences.update(Store(), body))


@router.post('/generate')
def generate(body: dict):
    try:
        return checked_resource(lambda: writing_learning.generate(Store(), body))
    except (ModelServiceUnavailable, TimeoutError, ConnectionError) as exc:
        raise HTTPException(503, '模型暂时不可用，请检查模型设置后重试') from exc

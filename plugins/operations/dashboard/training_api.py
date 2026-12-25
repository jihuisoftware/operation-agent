"""Writing training runs under the authenticated desktop workspace scope."""
from fastapi import APIRouter

from ..store import Store
from ..training import book, service
from .request_errors import checked_resource

router = APIRouter(prefix="/writing-training")


@router.get("")
def read(platform: str = "xiaohongshu"):
    return checked_resource(lambda: book.catalog(Store(), platform))


@router.post("")
def change(body: dict):
    return checked_resource(lambda: service.mutate(Store(), body))

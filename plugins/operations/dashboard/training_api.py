"""Writing training runs under the authenticated desktop workspace scope."""
from fastapi import APIRouter

from ..store import Store
from ..training import book, service
from .request_errors import checked_resource

router = APIRouter(prefix="/writing-training")


@router.get("")
def read(platform: str = "xiaohongshu"):
    return checked_resource(lambda: book.catalog(Store(), platform))


@router.post("/selection")
def prepare(body: dict):
    def preview():
        if (set(body) not in ({"platform", "selection"}, {"platform", "selection", "proposal"})
                or not isinstance(body["selection"], list) or ("proposal" in body and not isinstance(body["proposal"], dict))):
            raise ValueError("请从素材库重新选择资料")
        return book.catalog(Store(), body["platform"], selection=body["selection"], proposal=body.get("proposal"))
    return checked_resource(preview)


@router.post("")
def change(body: dict):
    return checked_resource(lambda: service.mutate(Store(), body))


@router.post("/link")
def link(body: dict):
    from ..training import links
    return checked_resource(lambda: links.preview(Store(), body))


@router.post("/example")
def example(body: dict):
    from ..training import library
    return checked_resource(lambda: library.detail(Store(), body))


@router.post("/evidence")
def evidence(body: dict):
    from ..training import selections
    return checked_resource(lambda: selections.evidence(Store(), body))

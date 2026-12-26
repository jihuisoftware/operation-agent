"""Profile-owned material library, with local image previews rather than remote hotlinks."""
import base64
import json

from fastapi import APIRouter, HTTPException, Query

from plugins.operations.store import Store
from plugins.operations import source_library

router = APIRouter(prefix="/sources")


@router.post("/unblock")
def unblock_source(body:dict):
    from ..recycle_materials import unblock
    from .request_errors import checked
    checked(lambda: unblock(Store(),body["url"]))
    return {"ok":True}


@router.get("")
def catalog(q: str = Query(default="", max_length=200), cursor: int = Query(default=0, ge=0),
            page: int | None = Query(default=None, ge=1), training: bool = False):
    return source_library.catalog(Store(), q, cursor, page=page, training=training)


@router.get("/images/{identity}")
def image(identity: str):
    from ..folder_files import verified_bytes
    store = Store()
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='source_image' AND id IN (?,?)", (identity,'reference-image:'+identity)).fetchone()
    if not row:
        raise HTTPException(404, "参考图片不存在")
    data = json.loads(row[0])
    try:
        raw = verified_bytes(store, 'source_image', identity, data['file'])
    except (OSError, ValueError) as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"mime": data["mime"], "data": base64.b64encode(raw).decode(), "authorized": False}


@router.get("/collection-report")
def collection_report():
    from plugins.operations.collection_report import report
    return report(Store())


@router.get("/{identity}")
def detail(identity: str):
    try:
        return source_library.detail(Store(), identity)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{identity}/reuse")
def reuse(identity: str, body: dict):
    try:
        return source_library.reuse(Store(), identity, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

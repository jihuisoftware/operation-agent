"""Private, scope-bound source allowance settings; saving never starts a batch."""
from fastapi import APIRouter

from .request_errors import checked_resource
from ..store import Store
from .. import collection_settings

router = APIRouter(prefix='/collection-budget')


@router.get('')
def read():
    return checked_resource(lambda: collection_settings.read(Store()))


@router.put('')
def save(body: dict):
    return checked_resource(lambda: collection_settings.save(Store(), body))


@router.put('/model-requests')
def save_guard(body: dict, business_id: str, topic_id: str):
    def update():
        store = Store()
        if (store.scope["business_id"], store.scope["id"]) != (business_id, topic_id):
            raise ValueError("请选择本次采集所属的业务和主题")
        return collection_settings.save_guard(store, body)

    return checked_resource(update)

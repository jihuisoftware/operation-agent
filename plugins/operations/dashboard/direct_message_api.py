"""Private desktop controls for the original incoming thread."""

from fastapi import APIRouter, HTTPException

from .request_errors import checked
from ..store import Store
from .. import direct_messages, messages
from ..execution_pause import ExecutionPaused
from ..outcomes import StageSkipped

router = APIRouter(prefix="/direct-messages")


@router.get("")
def inbox():
    return checked(lambda: direct_messages.inbox(Store()))


@router.post("/sync")
def sync(body: dict):
    try:
        return checked(lambda: direct_messages.sync(Store(), body))
    except (ExecutionPaused, StageSkipped) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/decision")
def decision(body: dict):
    from ..message_actions import change

    def apply():
        store = Store()
        if body["operation"] in ("verify", "sent", "unsent"):
            return direct_messages.reconcile(store, body)
        if body["operation"] == "send":
            return direct_messages.send(store, body)
        if (
            body["operation"] not in ("take", "handle")
            or messages.detail(store, body["id"])["kind"] != "dm"
        ):
            raise ValueError("请选择有效的私信操作")
        return change(store, body["id"], body)

    try:
        return checked(apply)
    except (ExecutionPaused, StageSkipped) as exc:
        raise HTTPException(409, str(exc)) from exc

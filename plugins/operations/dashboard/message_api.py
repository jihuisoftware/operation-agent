"""Shared account inbox, with operations scoped to the handling topic."""

from fastapi import APIRouter, HTTPException, Request

from .. import messages, shared_inbox
from ..execution_pause import ExecutionPaused
from ..message_actions import change
from ..store import Store
from .request_errors import checked, checked_resource

router = APIRouter(prefix="/messages")


@router.get("")
def listing(source: str = "", state: str = "", before: str = "0", platform: str = "", page: int | None = None):
    result = checked_resource(lambda: messages.listing(Store(), source, state, before, account_view=True, platform=platform, page=page))
    if source == "reply" and platform.startswith("manual-"):
        result["site_answers"] = 1
    return result


def _owner(request):
    if not request.query_params.get("business_id") or not request.query_params.get("topic_id"):
        raise HTTPException(400, "请明确指定接收手机线索的业务和主题")
    return Store()


@router.get("/phone-observations")
def phone_observations(request: Request, before: int = 0):
    return checked(lambda: shared_inbox.listing(_owner(request), before))


@router.post("/phone-observations")
def register_phone_observation(request: Request, body: dict):
    return checked(lambda: shared_inbox.handle(_owner(request), body))


@router.get("/site-answers")
def answer_book(platform: str, page: int = 1):
    from ..site_answer_book import catalog
    return checked(lambda: catalog(Store(), platform, page))


@router.post("/site-answers")
def withdraw_answer(body: dict):
    from ..site_answer_book import withdraw
    try:
        return withdraw(Store(), body)
    except messages.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{identity}/approval-status")
def reply_approval_status(identity: str, receipt: str):
    from ..site_reply_receipts import status

    return checked_resource(lambda: status(Store(), identity, receipt))


@router.get("/{identity:path}")
def detail(identity: str):
    def notification():
        row = messages.detail(Store(), identity, account_view=True)
        if row["kind"] not in ("reply", "follow", "reaction"):
            raise KeyError("消息处理页只展示平台通知")
        return row
    return checked_resource(notification)


@router.post("/sync-notifications")
def sync_notifications(body: dict | None = None):
    from ..notification_intake import sync
    from ..outcomes import StageSkipped
    try:
        return checked_resource(lambda: sync(Store(), platform=(body or {}).get("platform", "xiaohongshu")))
    except (ExecutionPaused, StageSkipped) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/{identity}")
def update(identity: str, body: dict):
    try:
        from .. import site_reply
        from ..message_review import decide
        store = Store()
        if isinstance(body.get("operation"), str) and body["operation"] in site_reply.OPERATIONS:
            return site_reply.handle(store, identity, body)
        if body.get("operation") == "site_release":
            from ..site_delivery import release_cancelled
            return release_cancelled(store, identity, body)
        if body.get("operation") == "site_verify":
            from ..site_delivery import recheck
            return recheck(store, identity, body)
        if body.get('operation') == 'answer':
            from ..conversation_owner import answer
            return answer(store, identity, body)
        if body.get('operation') in ('generate', 'approve', 'execute', 'reject', 'verify_review', 'retry_review', 'stop_preparation'):
            return decide(store, identity, body)
        row = messages.detail(store, identity)
        if row["kind"] == "reply" and body.get("operation") in ("take","handle"):
            return change(store, identity, body)
        if row["kind"] == "dm":
            raise ValueError("私信不属于平台通知")
        if row["kind"] in ("reaction", "follow", "reply") or row["state"].startswith("review_"):
            raise ValueError("此类通知使用 AI 方案审核流程")
        return change(store, identity, body)
    except (messages.Conflict, ExecutionPaused) as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

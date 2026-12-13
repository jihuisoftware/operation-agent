"""First-message bindings created by the desktop operator's explicit scope selection."""

from fastapi import APIRouter, HTTPException, Query
from state.store import SessionDB
from ..assistant_scope import bind, session_root, receipt_value
from ..workspaces import Workspaces
from .topic_chat_api import _accepted
from .topic_chat_api import FirstMessage

router = APIRouter()


@router.get("/assistant/business-chat")
def primary(business: str):
    from ..assistant_scope import business_chat
    directory = Workspaces()
    with directory.connection() as db:
        return {"session_id": business_chat(db, business)}


@router.post("/assistant/prepare")
def prepare(body: FirstMessage, kind: str, business: list[str] = Query(...)):
    directory = Workspaces()
    try:
        root = session_root(body.session_id)
        with directory.connection() as db:
            first = db.execute(
                "SELECT * FROM assistant_origins WHERE session_id=?", (root,)
            ).fetchone()
        with SessionDB(read_only=True) as history:
            row = history.get_session_list_row(body.session_id)
            if root != body.session_id:
                raise ValueError("请从新对话建立绑定")
            if first and first["submission_id"] == body.submission_id:
                bind(directory, root, business, kind)
                return {"context": first["context"]}
            if (
                row["message_count"]
                or first
                and _accepted(history, root, first["submission_id"])
            ):
                if first:
                    bind(directory, root, business, kind)
                    return {"context": None}
                raise ValueError("只可从新建业务或管理对话建立首次归属")
        names = [
            b["name"] for b in directory.catalog()["businesses"] if b["id"] in business
        ]
        context = (
            first["context"]
            if first
            else "授权业务："
            + "、".join(names)
            + "。运营设置、任务和产出通过 operations 系列工具办理。"
        )
        bind(directory, root, business, kind, origin=(body.submission_id, context))
        return {"context": context}
    except (KeyError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/assistant/cards")
def cards(session_id: str):
    import json
    import time

    directory = Workspaces()
    try:
        root = session_root(session_id)
    except ValueError:
        return {"pending": [], "receipts": []}
    with directory.connection() as db:
        pending = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT previews FROM assistant_approvals WHERE session_id=? AND decision='pending' AND expires>? ORDER BY rowid DESC",
                (root, time.time()),
            )
        ]
        receipts = [
            {
                "id": r["id"],
                "topic_id": r["topic_id"],
                "business_id": r["business_id"],
                **receipt_value(r),
            }
            for r in db.execute(
                """SELECT a.*,t.business_id FROM assistant_receipts a JOIN topics t ON a.topic_id=t.id
                      WHERE session_id=? ORDER BY a.rowid DESC LIMIT 6""",
                (root,),
            )
        ]
    from ..assistant_scope import resolve
    from ..operator_plan import snapshot
    try:
        kind, businesses, _ = resolve(directory, root)
    except ValueError:
        kind, businesses = None, []
    plan = None
    if kind == "business":
        summary = snapshot(directory, businesses[0], card_only=True)
        plan = {"business_id": businesses[0], **summary} if summary["active"] else None
    return {
        "plan": plan,
        "pending": [item for group in pending for item in group],
        "receipts": receipts,
    }

"""Business daily plan, evidence and platform enrollment for the desktop."""

from fastapi import APIRouter
from ..store import Store
from ..operator_plan import snapshot, revise
from ..operator_memory import decide
from .request_errors import checked

router = APIRouter()


@router.get("/operator")
def overview(day: str = "", since: str = ""):
    from datetime import date

    store = Store()
    selected = checked(lambda: date.fromisoformat(day).isoformat()) if day else None
    from ..planning.revisions import stamp

    business = store.scope["business_id"]
    token = stamp(store.workspace, business) if not selected else ""
    if token and token == since:
        return {"unchanged": True}
    return {**snapshot(store.workspace, business, selected), "snapshot_version": token}


@router.post("/operator/tasks/{key}")
def change_task(key: str, body: dict):
    store = Store()
    return checked(
        lambda: revise(
            store.workspace.store(store.scope["business_id"], body["target_topic"]),
            key,
            body,
        )
    )


@router.get("/operator/experiences/{key}/history")
def experience_history(key: str):
    from ..operator_experiments import learning_history

    store = Store()
    with store.workspace.connection() as db:
        return learning_history(db, store.scope["business_id"], key)


@router.post("/operator/experiences")
def add_experience(body: dict):
    from ..operator_memory import author

    return checked(lambda: author(Store(), body))


@router.post("/operator/experiences/{key}")
def change_experience(key: str, body: dict):
    return checked(lambda: decide(Store(), "experience", key, body))


@router.post("/operator/platforms/{key}")
def enroll(key: str, body: dict):
    return checked(lambda: decide(Store(), "candidate", key, body))


@router.post("/operator/trials/{key}")
def trial_receipt(key: str, body: dict):
    from ..platform_trials import record

    store = Store()
    return checked(
        lambda: record(
            store.workspace.store(store.scope["business_id"], body["target_topic"]),
            key,
            body,
        )
    )


@router.post("/operator/browse")
def browsing(body: dict):
    store = Store()
    from ..operator_memory import save
    from ..business_run import active

    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            not active(store, db)
            or body.get("epoch") != store.scope["run_epoch"]
            or type(body.get("enabled")) is not bool
        ):
            from fastapi import HTTPException

            raise HTTPException(409, "业务或浏览设置已变化")
        save(
            db,
            store.scope["business_id"],
            "operator_setting",
            {"id": "browse", "enabled": body["enabled"]},
        )
    return {"ok": True}


@router.get("/operator/platforms")
def candidates():
    from ..business_run import active
    from ..operator_memory import records

    store = Store()
    with store.workspace.connection() as db:
        db.execute("BEGIN")
        return {
            "candidates": records(db, store.scope["business_id"], "candidate"),
            "epoch": store.scope["run_epoch"],
            "active": active(store, db),
        }

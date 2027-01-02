"""Business daily plan, evidence and platform enrollment for the desktop."""

from fastapi import APIRouter
from ..store import Store
from ..operator_plan import snapshot, revise
from ..operator_memory import decide
from .request_errors import checked, checked_resource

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
    from ..operating_goals import read

    with store.connection() as db:
        goals = read(db, business) if not selected else None
    return {
        **snapshot(store.workspace, business, selected, objectives=goals),
        "snapshot_version": token,
        "objectives": goals,
    }


@router.post("/operator/objectives")
def objectives(body: dict):
    from ..operating_goals import revise

    return checked(lambda: revise(Store(), body))


def _weekly_topic(target):
    base = Store()
    if not isinstance(target, str) or not target:
        raise ValueError("请指定原经营判断所在的主题")
    if target == base.scope["id"]:
        return base
    return base.workspace.store(base.scope["business_id"], target)


@router.get("/operator/weekly/{key}/evidence")
def weekly_evidence(key: str, target_topic: str):
    from ..weekly_decisions import evidence
    return checked_resource(lambda: evidence(_weekly_topic(target_topic), key))


@router.post("/operator/weekly-measurements/{operation}")
def weekly_measurements(operation: str, body: dict):
    from ..measurement_batch import handle
    return checked_resource(lambda: handle(_weekly_topic(body.get("target_topic")), operation, body))


@router.post("/operator/weekly/{key}/withdraw")
def withdraw_weekly(key: str, body: dict):
    from ..weekly_decisions import withdraw
    return checked_resource(lambda: withdraw(_weekly_topic(body.get("target_topic")), key, body))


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


@router.get("/operator/experiences/{key}/trial")
def trial_work(key: str, revision: int, version: str):
    from ..trial_work import details
    return checked(lambda: details(Store(), key, revision, version))


@router.get("/operator/experiences/{key}/comparison")
def compare_experience(key: str, revision: int):
    from ..learning.daily_comparisons import preview
    return checked(lambda: preview(Store(), key, revision))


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
    from ..platform_evidence import cards

    store = Store()
    with store.workspace.connection() as db:
        db.execute("BEGIN")
        rows = records(db, store.scope["business_id"], "candidate")
        enabled = active(store, db)
    return {"candidates": cards(store.workspace, store.scope["business_id"], rows),
            "epoch": store.scope["run_epoch"], "active": enabled}


@router.post("/operator/try-writing")
def try_writing(body: dict):
    from ..try_writing import public, trial
    from ..model_errors import ModelServiceUnavailable
    from fastapi import HTTPException

    try:
        return checked(lambda: public(trial(Store(), body)))
    except ModelServiceUnavailable as exc:
        raise HTTPException(
            409, "模型暂不可用，请先核对服务和用量，不会自动重复请求"
        ) from exc


@router.get("/operator/try-writing/{request}")
def try_state(request: str):
    from ..try_writing import public, status

    return checked(lambda: public(status(Store(), request)))


@router.post("/operator/try-writing/{request}/cancel")
def cancel_try(request: str):
    from ..try_writing import public, status

    return checked(lambda: public(status(Store(), request, True)))


@router.get("/operator/draft-costs")
def draft_costs(content: str):
    from ..draft_costs import summary

    return checked(lambda: summary(Store(), content))


@router.get("/operator/cover-grid")
def cover_grid(content: str):
    from ..editorial import grid

    return checked(lambda: grid(Store(), content))


@router.post("/operator/thread-note")
def thread_note(body: dict):
    from ..thread_notes import edit

    def perform():
        store = Store()
        result = edit(store, body["id"], body.get("note"))
        return {**result, "epoch": store.scope["run_epoch"]}

    return checked(perform)


@router.get("/operator/agenda")
def topic_agenda(offset: int = 0):
    from ..agenda import agenda

    return checked(lambda: agenda(Store(), offset))


@router.get("/operator/activity")
def activity():
    from ..overview import activity_trend
    from ..policy import local_day

    store = Store()
    with store.connection() as db:
        return activity_trend(db, local_day(store.policy()[1]))

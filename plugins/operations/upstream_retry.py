"""Retry only the failed organization claim for the topic's current source set."""

from datetime import UTC, datetime
import json


def target(store, policy, day, slots):
    from .daily_tasks import internal_slots

    if not policy["modules"]["topics"] or not policy["modules"]["organize"]:
        return None
    slot = next(
        (
            s
            for d, stage, s, state, _ in slots
            if d == day and stage == "organize" and state == "failed"
        ),
        None,
    )
    if not slot:
        return None
    from .organization import materials

    pairs = materials(store, policy, day)
    if not any(row is None for _, row in pairs) or any(
        row and row.get("relevant") for _, row in pairs
    ):
        return None
    with store.connection() as db:
        downstream = db.execute(
            """SELECT slot,state,detail FROM runs WHERE day=? AND stage='topics'
            AND slot LIKE 'daily:%' ORDER BY rowid DESC LIMIT 1""",
            (day,),
        ).fetchone()
        topic_slot = dict(internal_slots(store, policy, day)).get("topics")
        if downstream and downstream["slot"].split(":retry:")[0] == topic_slot:
            if (
                downstream["state"] != "skipped"
                or "没有当前主题可用的整理资料" not in downstream["detail"]
            ):
                return None
        failed = last_claim(db, day, slot)
        if (
            failed
            and failed["state"] == "failed"
            and failed["version"] == store.policy()[0]
        ):
            return {
                "day": day,
                "slot": slot,
                "failed_id": failed["id"],
                "stage": "organize",
                "kind": "retry_organize",
                "detail": "选题等待资料整理：本批资料整理失败，可单独重试。",
            }
    return None


def last_claim(db, day, slot):
    return db.execute(
        """SELECT id,state,version FROM runs WHERE day=? AND stage='organize'
        AND (slot=? OR slot GLOB ?) ORDER BY rowid DESC LIMIT 1""",
        (day, slot, slot + ":retry:*"),
    ).fetchone()


def enqueue(store, body, now=None):
    from .daily_tasks import period, slot_states
    from .workspace_execution import check_running
    from .policy import now_iso
    from .store import encoded
    from .model_auth import guard

    check_running(store)
    version, policy = store.policy()
    now = now or datetime.now(UTC)
    local, within = period(policy, now)
    day = local.date().isoformat()
    if (
        version != body.get("version")
        or day != body.get("day")
        or not within
        or not policy["enabled"]
        or policy["paused"]
        or (policy["deadline"] and day > policy["deadline"][:10])
    ):
        raise ValueError("当前计划或运营时段已变化，请刷新")
    from .model_errors import ModelServiceUnavailable

    try:
        guard(store, "text")
    except ModelServiceUnavailable as exc:
        raise ValueError("请先验证模型凭据") from exc
    receipt = {"detail": "已安排重试本批资料整理，完成后后台会重新检查选题条件"}
    with store.connection() as db:
        existing = db.execute(
            "SELECT data FROM objects WHERE kind='organization_retry' AND id=?",
            ("organization-retry:" + str(body.get("failed_id")),),
        ).fetchone()
    if existing:
        intent = json.loads(existing[0])
        if (intent.get("day"), intent.get("version")) == (day, version):
            return receipt
    wanted = target(store, policy, day, slot_states(store, policy, now, None))
    if not wanted or wanted["failed_id"] != body.get("failed_id"):
        raise ValueError("资料批次或任务状态已变化，请刷新")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = last_claim(db, day, wanted["slot"])
        if (
            not row
            or row["id"] != wanted["failed_id"]
            or row["state"] != "failed"
            or db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
            != version
        ):
            raise ValueError("任务状态已变化，请刷新")
        db.execute(
            "INSERT OR IGNORE INTO objects VALUES (?,'organization_retry',?,?)",
            (
                "organization-retry:" + row["id"],
                encoded({"slot": wanted["slot"], "version": version, "day": day}),
                now_iso(),
            ),
        )
    return receipt


def requested(db, day, version, slot, failed_id):
    row = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='organization_retry'",
        ("organization-retry:" + failed_id,),
    ).fetchone()
    if not row:
        return False
    intent = json.loads(row[0])
    return (intent.get("day"), intent.get("version"), intent.get("slot")) == (
        day,
        version,
        slot,
    )

"""One explicit retry per failed internal run, consumed under the normal topic lease."""

import json

from .daily_tasks import INTERNAL, period
from .model_budget_ledger import TokenBudgetReached
from .policy import now_iso
from .store import encoded


def check(store, row, policy, now):
    day, stage, slot = row["day"], row["stage"], row["slot"]
    local, opened = period(policy, now)
    if (
        not opened
        or day != local.date().isoformat()
        or not policy["enabled"]
        or policy["paused"]
    ):
        raise ValueError("当前计划、日期或时段不允许重试")
    if row["state"] not in ("failed", "interrupted", "needs_attention") or (
        stage not in INTERNAL and not stage.startswith("custom_")
    ):
        raise ValueError("仅可定点重试失败的内部步骤，平台动作请先核验")
    base = slot.split(":retry:")[0]
    if not base.startswith(("daily:", "manual:")):
        raise ValueError("该批次有独立恢复入口")
    if stage in INTERNAL and not policy["modules"].get(stage):
        raise ValueError("该模块已停用")
    with store.connection() as db:
        latest = db.execute(
            "SELECT id FROM runs WHERE day=? AND stage=? AND (slot=? OR substr(slot,1,?)=?) ORDER BY rowid DESC LIMIT 1",
            (day, stage, base, len(base) + 7, base + ":retry:"),
        ).fetchone()
        if not latest or latest["id"] != row["id"]:
            raise ValueError("此步骤已有后续尝试，请刷新")
    return base


def enqueue(store, row):
    from datetime import datetime, UTC

    version, policy = store.policy()
    base = check(store, row, policy, datetime.now(UTC))
    if version != row["version"]:
        raise ValueError("运营规则已变化，请重新检查任务")
    key = "assistant-retry:" + row["id"]
    store.put(
        "assistant_retry", {"run_id": row["id"], "base": base, "state": "pending"}, key
    )
    return {
        "request": key,
        "stage": row["stage"],
        "detail": "下一轮仅重试指定的内部步骤",
    }


def drain(store, now):
    from .assistant_flow import pin
    from .runtime import _execute

    with store.connection() as db:
        wanted = db.execute(
            "SELECT id,data FROM objects WHERE kind='assistant_retry' AND json_extract(data,'$.state')='pending' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not wanted:
            return None
        request = json.loads(wanted["data"])
        run = db.execute(
            "SELECT * FROM runs WHERE id=?", (request["run_id"],)
        ).fetchone()
    version, policy = store.policy()
    slot = request["base"] + ":retry:" + request["run_id"]
    try:
        if version != run["version"]:
            raise ValueError("规则版本已变化")
        check(store, run, policy, now)
        day, stage = run["day"], run["stage"]
        manual = request["base"].startswith("manual:")
        pin(store, day, request["base"] if manual else "day:" + day)
        if stage.startswith("custom_") and not any(
            n["id"] == stage for n in store.workflow_nodes or []
        ):
            raise ValueError("原流程节点已不存在")
        ident = store.start_run(day, stage, slot, version)
        if ident:
            store.manual_run_id = request["base"][7:] if manual else None
            store.daily_slot = slot
            store.daily_writing = stage == "content"
            try:
                _execute(store, policy, day, version, stage, ident)
            finally:
                store.manual_run_id = None
                store.daily_slot = None
                store.daily_writing = False
        detail = "已检查指定步骤，结果见运行记录"
    except TokenBudgetReached:
        raise
    except ValueError as exc:
        detail = str(exc)
    with store.connection() as db:
        db.execute(
            "UPDATE objects SET data=json_set(data,'$.state','processed','$.detail',?,'$.finished',?) WHERE id=?",
            (detail, now_iso(), wanted["id"]),
        )
    return detail

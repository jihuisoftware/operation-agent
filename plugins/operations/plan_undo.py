"""Reverse the latest untouched editorial adjustment inside the task write transaction."""

from datetime import datetime
import json

from .operator_decisions import ADJUSTABLE, history
from .operator_targets import target
from .operator_notices import withdraw_review
from .policy import now_iso


def reversible(row, changes):
    if not changes or row["stage"] not in ADJUSTABLE:
        return False
    last = changes[0]
    if last.get("actor") != "agent" or last.get("revision") != row["revision"]:
        return False
    if row["state"] not in ("ready", "review") and not (
        row["stage"] == "browse" and row["state"] == "skipped" and last.get("mode") == "skip"
    ):
        return False
    return (
        last.get("previous") == "ready" and last.get("state") == row["state"]
        and last.get("instruction") == row["instruction"] and last.get("reason") == row["reason"]
        and isinstance(last.get("previous_instruction"), str) and isinstance(last.get("previous_reason"), str)
        and not any(change["actor"] == "operator" for change in changes)
    )


def available(task, *, epoch, version, now):
    return bool(
        not task["run_id"] and task["epoch"] == epoch and task["policy_version"] == version
        and task.get("deadline") and now < datetime.fromisoformat(task["deadline"])
        and reversible(task, task["changes"])
    )


def check_activation(store, db, row, policy, instant):
    """Approving a change or restoring the ready state must respect the original target."""
    fresh = target(store, db, row["stage"], row["slot"], policy, row["day"])
    existing = db.execute("SELECT data FROM operator_targets WHERE task_id=?", (row["id"],)).fetchone()
    if existing and json.loads(existing[0])["accounts"] != fresh["accounts"]:
        raise ValueError("登录账号已经变化，请刷新后核对新账号")
    if instant >= datetime.fromisoformat(fresh["deadline"]):
        raise ValueError("审批时段已结束，旧任务不能再启动")


def restore(store, db, row, body, policy, instant):
    if (body.keys() - {"action", "epoch", "revision", "target_topic"}
            or type(body.get("epoch")) is not int or type(body.get("revision")) is not int
            or body.get("target_topic", store.scope["id"]) != store.scope["id"]):
        raise ValueError("请重新核对要撤销的任务版本和主题")
    changes = history(db, row["day"])[row["id"]]
    if not reversible(row, changes):
        raise ValueError("只能撤销尚未执行且未被人工处理的最近一次智能体调整")
    check_activation(store, db, row, policy, instant)
    prior = changes[0]
    if row["state"] == "review":
        withdraw_review(store, db, row["id"], row["revision"])
    db.execute(
        "UPDATE operator_tasks SET state='ready',instruction=?,reason=?,revision=revision+1,updated=? WHERE id=?",
        (prior["previous_instruction"], prior["previous_reason"], now_iso(), row["id"]),
    )
    store.write_event(db, "operator_plan_change", {
        "task_id": row["id"], "day": row["day"], "actor": "operator", "action": "undo",
        "reverted_revision": row["revision"], "revision": row["revision"] + 1,
        "previous": row["state"], "previous_instruction": row["instruction"], "previous_reason": row["reason"],
        "state": "ready", "instruction": prior["previous_instruction"], "reason": prior["previous_reason"],
    })
    return {"ok": True}

"""Shared held-page checks and reversible, two-observation website lessons."""
import re

FIELDS = {"worker", "site", "principal", "version", "generation", "rule", "sample", "local", "action"}
STALE = "页面、账号或学习步骤已变化，请重新识别"
KEY = "topic=? AND account=? AND site=? AND principal=?"


def valid_binding(body):
    return (body["local"] is True and type(body["generation"]) is int and type(body["version"]) is int
            and isinstance(body["worker"], str) and bool(body["worker"])
            and isinstance(body["site"], str) and re.fullmatch(r"manual-[a-f0-9]{32}", body["site"])
            and all(fingerprint(body[k]) for k in ("principal", "sample")))


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def scope_for(store, db, body, task):
    from . import web_automation, web_control, web_draft_checks
    from .session_authority import revision
    from .worker_heartbeat import connected

    if not store.workspace or not connected(db, body["worker"]) or web_control.task_conflict(db):
        raise ValueError(STALE)
    policy = web_automation._authorize(store, db, {**body, "task": task}, local=True)
    scope = store.scope
    key = (scope["id"], scope["account"], body["site"], body["principal"])
    login = web_draft_checks.recent_login(db, key[1], key[2], body["worker"])
    if not login or web_automation.digest(login["account_id"]) != body["principal"]:
        raise ValueError("请在本窗口检查登录并核对当前账号后再识别")
    account = login["account_id"]
    selection = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    return key, account, policy, [str(store.workspace.root), scope["business_id"], key, scope["run_epoch"],
                 revision(db, "binding", scope["business_id"]),
                 revision(db, "topic_review", scope["id"]), login["checked"],
                 revision(db, "manual_login", key[1] + ":" + key[2]), selection[0] if selection else None]


def _replace(state, rule, sample):
    previous = state.get("rule") if state.get("passes") == 2 else state.get("previous")
    result = dict(rule=rule, passes=0, version=state.get("version", 0) + 1, samples=[sample])
    if previous and previous != rule:
        result["previous"] = previous
    return result


def change(state, body, *, verified=None):
    action, rule, sample = body["action"], body["rule"], body["sample"]
    if action == "adopt":
        if "rule" in state and not state.get("blocked"):
            raise ValueError("已有学习规则，请先验证或确认变化并冻结")
        return _replace(state, rule, sample)
    if "rule" not in state:
        raise ValueError(STALE)
    if action == "forget":
        return {}
    if action == "restore" and state.get("previous"):
        return _replace(state, state["previous"], sample)
    if action != "verify" or state.get("blocked"):
        raise ValueError(STALE)
    if state["rule"] != rule:
        return {**state, "blocked": True}
    if sample in state["samples"] or state["passes"] >= 2:
        raise ValueError("请重新打开页面验证，同一页面不能重复计数")
    result = {**state, "passes": state["passes"] + 1, "samples": [*state["samples"], sample]}
    if verified:
        verified(result, body)
    return result


def matches(state, rule):
    return state.get("passes") == 2 and not state.get("blocked") and state["rule"] == rule

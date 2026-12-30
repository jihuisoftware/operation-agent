"""Account-scoped login checks; diagnostic only, never an authorization source."""
import hashlib
import json
import time
from datetime import UTC, datetime


SCHEMA = """
CREATE TABLE IF NOT EXISTS login_history(
    id INTEGER PRIMARY KEY, slot TEXT NOT NULL, platform TEXT NOT NULL, checked REAL NOT NULL,
    previous TEXT NOT NULL, state TEXT NOT NULL, fingerprint TEXT NOT NULL,
    source TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS login_history_by_platform ON login_history(slot, platform, id DESC);
CREATE INDEX IF NOT EXISTS login_history_by_account ON login_history(slot, id DESC);
CREATE INDEX IF NOT EXISTS login_history_identity ON login_history(slot, platform, id DESC) WHERE fingerprint!='';
"""

SIGNALS = {
    "login_button": "页面持续显示登录按钮",
    "login_panel": "页面显示登录面板",
    "expired": "平台页面明确提示登录失效",
    "blank": "账号检查页面为空白",
    "unreadable": "未能读取页面登录状态",
    "timeout": "登录检查超时，未确认账号",
}
REASONS = {
    "logged_in": "已识别登录标志",
    "logged_out": "页面要求登录",
    "verification": "页面要求安全验证",
    "unknown": "未识别到明确的登录或退出标志",
    "mismatch": "实际账号与任务要求不一致",
}
TASKS = {
    "account": "账号核验", "publish": "图文发布", "inbox": "接收消息",
    "verify": "动作核对", "interact": "平台互动", "message_review": "通知办理",
}
ERROR_STATES = {
    "AUTH_REQUIRED": "logged_out", "VERIFICATION_REQUIRED": "verification", "ACCOUNT_CHANGED": "mismatch",
}


def _table(store):
    return "directory.login_history" if store.workspace else "main.login_history"


def record(store, db, platform, state, *, identity="", source="运营平台", signal=None, changes_only=False):
    from .execution_pause import account_key

    table = _table(store)
    slot = account_key(store, db)
    last = db.execute(
        f"SELECT id,state,fingerprint FROM {table} WHERE slot=? AND platform=? ORDER BY id DESC LIMIT 1",
        (slot, platform),
    ).fetchone()
    fingerprint = ""
    if state == "logged_in" and isinstance(identity, str) and identity:
        fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    switched = False
    if fingerprint and last and last["fingerprint"] != fingerprint:
        previous = db.execute(
            f"SELECT fingerprint FROM {table} WHERE slot=? AND platform=? AND fingerprint!='' ORDER BY id DESC LIMIT 1",
            (slot, platform),
        ).fetchone()
        switched = bool(previous and previous["fingerprint"] != fingerprint)
    if changes_only and last and last["state"] == state and not switched:
        if fingerprint and not last["fingerprint"]:
            db.execute(f"UPDATE {table} SET fingerprint=? WHERE id=?", (fingerprint, last["id"]))
        return
    reason = SIGNALS.get(signal, REASONS[state]) if isinstance(signal, str) else REASONS[state]
    if switched:
        reason = "检测到登录账号切换"
    db.execute(
        f"INSERT INTO {table}(slot,platform,checked,previous,state,fingerprint,source,reason) VALUES (?,?,?,?,?,?,?,?)",
        (slot, platform, time.time(), last["state"] if last else "unchecked", state, fingerprint, source, reason),
    )


def _task(command, stage):
    payload = json.loads(command["payload"])
    inventory = payload.get("readonly_inventory")
    platform = {"weibo_notifications": "weibo", "zhihu_notifications": "zhihu"}.get(str(inventory), "xiaohongshu")
    if inventory == "site_notifications":
        return payload["platform"], stage + " · 接收通知"
    if command["kind"] == "message_review" and payload.get("source") == "site_reply":
        return payload["platform"], stage + " · 网页回复"
    if command["kind"] == "message_review" and payload.get("platform") == "zhihu":
        platform = "zhihu"
    name = TASKS.get(command["kind"], "网页操作")
    if inventory in ("notifications", "weibo_notifications", "zhihu_notifications"):
        name = "接收平台通知"
    elif inventory == "xiaohongshu_peers":
        name = "运营研究"
    elif inventory == "xiaohongshu_collection":
        name = "笔记采集"
    elif inventory == "xiaohongshu_metrics":
        name = "读取作品累计数据"
    elif payload.get("wake_probe"):
        name = "唤醒重验"
    elif payload.get("resume_probe"):
        name = "恢复核验"
    return platform, stage + " · " + name


def account_step(store, db, command, result, stage="任务前"):
    from .business_run import active
    from .login_status import STATES

    if not isinstance(result, dict) or not isinstance(result.get("state"), str) or result["state"] not in STATES:
        return
    if not active(store, db):
        return
    if store.workspace and json.loads(command["payload"]).get("run_epoch") != store.scope["run_epoch"]:
        return
    platform, source = _task(command, stage)
    record(store, db, platform, result["state"], source=source, identity=result.get("account_id"),
           signal=result.get("signal"))


def task_check(store, body):
    from .login_status import STATES

    stage = {"before": "任务前", "during": "任务中"}.get(body.get("stage"))
    if not stage or body.get("state") not in STATES or set(body) - {"id", "worker", "stage", "state", "signal"}:
        raise ValueError("登录检查格式无效")
    if body.get("signal") is not None and body["signal"] not in SIGNALS:
        raise ValueError("未知登录检查原因")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        command = db.execute(
            "SELECT * FROM commands WHERE id=? AND worker=? AND state='running' AND expires>?",
            (body["id"], body["worker"], time.time()),
        ).fetchone()
        if not command:
            raise ValueError("登录检查不属于当前任务")
        account_step(store, db, command, body, stage)
    return {"ok": True}


def receipt(store, db, command, result):
    if "cause_at" in result or result.get("late_receipt"):
        return
    platform, source = _task(command, "任务中")
    state = ERROR_STATES.get(str(result.get("error_code")))
    signal = result.get("login_signal")
    identity = result.get("account_id")
    if not state and isinstance(signal, str):
        state = {"timeout": "unknown", "blank": "unknown", "unreadable": "unknown",
                 "mismatch": "mismatch"}.get(signal)
    if not state and command["kind"] == "account":
        if platform != "xiaohongshu":
            if result.get("notification_platform") == platform and result.get("platform_identity"):
                state, identity = "logged_in", result["platform_identity"]
        elif result.get("state") in ("logged_in", "logged_out", "verification", "unknown"):
            state = result["state"]
        elif identity and "state" not in result:
            state = "logged_in"
    if state:
        check = db.execute(
            "SELECT json_extract(data,'$.result.state') FROM objects WHERE id GLOB ? "
            "AND json_extract(data,'$.name')='account' LIMIT 1",
            (f"browser-step:{command['id']}:*:completed",),
        ).fetchone()
        if check and check[0] == state:
            return
        if not check and platform == "xiaohongshu" and command["kind"] != "message_review":
            platform, source = _task(command, "任务前")
        record(store, db, platform, state, identity=identity, source=source, signal=signal)


def history(store, platform=None, before=None):
    from .execution_pause import account_key
    from .login_status import PLATFORMS

    names = {key: name for key, name, _ in PLATFORMS}
    from .login_status import manual_sites
    with store.connection() as db:
        names.update({key: page["name"] for key, page in manual_sites(store, db).items()})
        if platform is not None and platform not in names:
            raise ValueError("未知登录平台")
        query = f"SELECT id,platform,checked,previous,state,source,reason FROM {_table(store)} WHERE slot=?"
        params = [account_key(store, db)]
        if platform:
            query += " AND platform=?"
            params.append(platform)
        if before is not None:
            query += " AND id<?"
            params.append(before)
        rows = db.execute(query + " ORDER BY id DESC LIMIT 31", params).fetchall()
    items = []
    for row in rows[:30]:
        item = dict(row)
        item["name"] = names.get(row["platform"], row["platform"])
        item["at"] = datetime.fromtimestamp(item.pop("checked"), UTC).isoformat()
        items.append(item)
    return {"items": items, "before": items[-1]["id"] if len(rows) > 30 else None}

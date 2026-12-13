"""Manually requested, verified inbound conversations on a capable platform page."""

import json
import uuid

from . import messages
from .business_run import active
from .policy import local_day, receiving
from .workspace_execution import check_running


def authorized(policy):
    return bool((policy.get("receive") or {}).get("dm") and receiving(policy, "dm"))


def account_revision(store, db):
    key = "account-change:" + store.scope["account"] + ":xiaohongshu"
    row = db.execute(
        "SELECT data FROM directory.preferences WHERE id=?", (key,)
    ).fetchone()
    return row[0] if row else ""


def inbox(store):
    from .operator_targets import account_identity
    from .message_storage import initialize

    initialize(store)
    version, policy = store.policy()
    with store.connection() as db:
        account = account_identity(db, store.scope["account"], "xiaohongshu")
        marker = account_revision(store, db)
        rows, args = messages.query(store, "dm")
        data = db.execute(
            "SELECT *"
            + rows
            + " AND account=? AND slot=? AND json_extract(item,'$.thread_id') IS NOT NULL "
            "ORDER BY cursor DESC LIMIT 100",
            (*args, account, store.scope["account"]),
        ).fetchall()
        running = active(store, db) and policy["enabled"] and not policy["paused"]
    return {
        "items": [
            {
                **messages.present(row),
                "thread": json.loads(row["item"])["thread_id"],
                "delivery": row["delivery"],
            }
            for row in data
        ],
        "version": version,
        "epoch": store.scope["run_epoch"],
        "account": account,
        "account_revision": marker,
        "receive": running and authorized(policy),
        "send": running and policy["allowed"]["dm"],
        "knowledge": policy["knowledge"] if running else [],
    }


def sync(store, body):
    from .workflow import browser, resolve_account

    version, policy = store.policy()
    check_running(store, web=True)
    if version != body.get("version") or store.scope["run_epoch"] != body.get("epoch"):
        raise ValueError("运营规则或业务已切换")
    if not policy["enabled"] or policy["paused"] or not authorized(policy):
        raise ValueError("请先启用通知处理并授权接收私信")
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError("该主题正在执行任务，请稍后再接收")
    try:
        account = resolve_account(store, policy)
        if body.get("account") and body["account"] != account:
            raise ValueError("登录账号已切换，请刷新")
        result = browser(
            store,
            "inbox",
            {
                "kind": "dm",
                "account_id": account,
                "operator_dm": "receive",
                "intake_version": version,
            },
        )
        items = result.get("items")
        if (
            result.get("account_id") != account
            or not isinstance(items, list)
            or store.policy()[0] != version
        ):
            raise ValueError("私信账号或接收权限发生变化")
        incoming = [
            item
            for item in items
            if isinstance(item, dict)
            and item.get("direction") == "incoming"
            and item.get("inbound") is True
            and item.get("thread_id")
            and item.get("id")
            and item.get("text")
        ]
        check_running(store, web=True)
        messages.read_items(
            store,
            "dm",
            account,
            incoming,
            auto=False,
            day=local_day(policy),
            dm_version=version,
        )
        return {"count": len(incoming)}
    finally:
        store.release(token)


def send(store, body):
    version, policy = store.policy()
    check_running(store, web=True)
    if body.get("epoch") != store.scope["run_epoch"] or version != body.get("version"):
        raise ValueError("计划已变化，请重新确认")
    if not authorized(policy):
        raise ValueError("接收私信未授权")
    index = body.get("knowledge")
    if type(index) is not int or index < 0 or index >= len(policy["knowledge"]):
        raise ValueError("请选择已经确认的答复")
    text = policy["knowledge"][index]
    if not text.strip() or len(text) > 500 or body.get("text") != text:
        raise ValueError("知识条目已变化或内容超长，请重新确认")
    if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
        raise ValueError("运营目标已过期")
    with store.connection() as db:
        row = messages.lookup(store, db, body["id"])
        if row["kind"] != "dm" or body.get("account") != row["account"]:
            raise ValueError("目标账号或消息不匹配")
        item = json.loads(row["item"])
    action = {
        "kind": "dm",
        "account_id": row["account"],
        "target": row["target"],
        "item": item,
        "inbound": True,
        "text": text,
        "knowledge_ids": [index],
        "operator_dm": "approved",
        "account_revision": body["account_revision"],
        "reason": "运营人员确认原消息与答复",
    }
    result = store.reserve_action(
        action, version, dm_request=(row["id"], body["revision"])
    )
    if not result:
        raise messages.Conflict("该私信已有处理记录，请刷新")
    return {"action_id": result}


def require_match(store, db, action, request):
    from .operator_targets import account_identity

    if action["kind"] != "dm" or action.get("operator_dm") != "approved":
        raise ValueError("缺少逐条确认")
    ident, revision = request
    row = messages.lookup(store, db, ident)
    item = json.loads(row["item"])
    if (
        not active(store, db)
        or row["kind"] != "dm"
        or row["state"] not in ("manual", "working")
        or row["action_id"]
    ):
        raise messages.Conflict("私信状态已变化")
    if (
        row["slot"] != store.scope["account"]
        or account_revision(store, db) != action["account_revision"]
        or row["target"] != action["target"]
        or row["account"] != action["account_id"]
    ):
        raise messages.Conflict("私信接收账号或目标已变化")
    if (
        not item.get("thread_id")
        or item.get("inbound") is not True
        or item.get("direction") != "incoming"
        or item != action["item"]
        or messages.present(row)["revision"] != revision
    ):
        raise messages.Conflict("无法确认原始来信，请重新接收")
    if account_identity(db, store.scope["account"], "xiaohongshu") != row["account"]:
        raise messages.Conflict("请使用原来信账号处理")


def verify_access(store, db, payload):
    from .policy import stored_policy

    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if (
        not active(store, db)
        or not authorized(policy)
        or not policy["enabled"]
        or policy["paused"]
        or version != payload["policy_version"]
        or payload.get("operator_dm") not in ("receive", "approved", "verify")
    ):
        raise ValueError("私信授权或计划版本已变化")
    if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
        raise ValueError("运营目标已过期")
    if payload.get("operator_dm") == "verify":
        check_readback(store, db, payload)
    return policy


def verify_submission(store, db, payload, account, command_id):
    from .policy import permitted
    from .message_storage import table

    policy = verify_access(store, db, payload)
    if (
        not account
        or payload["account_id"] != account
        or payload.get("account_revision") != account_revision(store, db)
        or payload.get("operator_dm") != "approved"
        or permitted(policy, payload)
    ):
        raise ValueError("发送账号或答复授权发生变化")
    row = db.execute(
        f"""SELECT m.item FROM {table(store)} m JOIN commands c ON m.action_id=c.action_id
                       WHERE c.id=? AND m.topic=? AND m.account=? AND m.slot=? AND m.kind='dm'
                       AND m.target=? AND m.status='action' AND m.reply=?""",
        (
            command_id,
            store.scope["id"],
            account,
            store.scope["account"],
            payload["target"],
            payload["text"],
        ),
    ).fetchone()
    if not row or json.loads(row[0]) != payload["item"]:
        raise ValueError("来信已变化，请在原会话核对")


def check_readback(store, db, payload):
    from .operator_targets import account_identity
    from .message_storage import table

    slot = store.scope["account"]
    if (
        not active(store, db)
        or payload.get("account_revision") != account_revision(store, db)
        or not payload.get("account_id")
        or account_identity(db, slot, "xiaohongshu") != payload["account_id"]
    ):
        raise messages.Conflict("私信账号已变化，请核对原账号")
    row = db.execute(
        f"SELECT item,reply FROM {table(store)} WHERE topic=? AND slot=? AND account=? AND kind='dm' AND action_id=? AND target=?",
        (
            store.scope["id"],
            slot,
            payload["account_id"],
            payload["verification_action_id"],
            payload["target"],
        ),
    ).fetchone()
    if (
        not row
        or json.loads(row["item"]) != payload["item"]
        or row["reply"] != payload["text"]
    ):
        raise messages.Conflict("私信记录已变化，请人工核对")


def matched_action(store, db, body):
    from .operator_targets import account_identity

    row = messages.lookup(store, db, body["id"])
    if (
        not active(store, db)
        or store.scope["run_epoch"] != body["epoch"]
        or row["kind"] != "dm"
        or row["account"] != body["account"]
        or row["slot"] != store.scope["account"]
        or row["account"] != account_identity(db, row["slot"], "xiaohongshu")
        or body["account_revision"] != account_revision(store, db)
        or body["revision"] != messages.present(row)["revision"]
        or not row["action_id"]
        or row["action_id"] != body["action_id"]
    ):
        raise messages.Conflict("原私信、业务或账号已变化，请刷新")
    return row["action_id"]


def reconcile(store, body):
    from .action_history import resolve
    from .review_queue import queue

    if body["operation"] == "verify":
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            key = matched_action(store, db, body)
            action = db.execute(
                "SELECT * FROM actions WHERE id=? AND kind='dm'", (key,)
            ).fetchone()
            if not action or action["state"] not in ("unknown", "submitted"):
                raise messages.Conflict("当前私信无需网页核对")
            verify_access(
                store, db, {"policy_version": body["version"], "operator_dm": "receive"}
            )
            check_running(store, web=True, db=db)
            return {
                "command_id": queue(
                    db, action, body["version"], force=True, store=store
                )
            }
    state = {"sent": "confirmed", "unsent": "confirmed_not_published"}[
        body["operation"]
    ]
    return resolve(store, body["action_id"], state, body["evidence"], dm_request=body)

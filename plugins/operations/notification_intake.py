"""Manually receive the three notification tabs into the bound account inbox."""
import hashlib
import json
import uuid

from .message_time import observation_time, platform_fields
from .messages import read_items
from .policy import local_day
from .interaction.authorization import selected as selected_sources
from .workflow import browser, resolve_account
from .workspace_execution import check_running

SOURCES = ("reply", "reaction", "follow")


def retry_account(store, policy, platform="xiaohongshu"):
    """Only a terminal, unsubmitted notification read can authorize a new read-only probe."""
    from .execution_pause import block
    from .readiness import web_block_reason

    with store.connection() as db:
        stopped = block(store, db)
        if not stopped or stopped.get("error_code") not in ("BROWSER_UNAVAILABLE", "SYSTEM_SUSPENDED", "COMMAND_EXPIRED"):
            return None
        if stopped.get("submitted") is not False or stopped.get("dispatch_state") not in ("read_only", "not_started"):
            return None
        row = db.execute("SELECT payload FROM commands WHERE id=? AND kind IN ('inbox','account') "
                         "AND action_id IS NULL AND state IN ('done','interrupted')",
                         (stopped.get("cause_command_id"),)).fetchone()
        if not row:
            return None
        payload = json.loads(row["payload"])
        if platform == "zhihu" and payload.get("readonly_inventory") == "zhihu_notifications":
            return True
        account = payload.get("account_id")
        if not account or payload.get("notification_source") not in SOURCES:
            return None
        held = web_block_reason(db)
        if held:
            raise ValueError(held)
        if store.workspace:
            linked = db.execute("SELECT identity FROM directory.accounts WHERE id=?", (store.scope["account"],)).fetchone()
            if not linked or (linked["identity"] and linked["identity"] != account):
                raise ValueError("原收件账号与当前绑定不一致，请重新核对账号")
        if policy["account_id"] and account != policy["account_id"]:
            raise ValueError("原收件账号与当前计划不一致，请重新核对账号")
        return account


def sync(store, *, platform="xiaohongshu"):
    if platform not in ("xiaohongshu", "zhihu"):
        raise ValueError("请选择小红书或知乎")
    version, policy = store.policy()
    check_running(store)
    if not policy["enabled"] or policy["paused"]:
        raise ValueError("请启用当前主题计划并解除暂停，再接收平台通知")
    sources = selected_sources(policy, platform)
    if not sources:
        raise ValueError("请先开启该平台和需要接收的通知来源")
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError("当前主题有任务在运行，请在任务完成后接收")
    try:
        from .web_control import release_for_task
        release_for_task(store)
        retry = retry_account(store, policy, platform)
        if not retry:
            check_running(store, web=True)
        return receive_locked(store, policy, version, platform, sources, retry=retry)
    finally:
        store.release(token)


def receive_locked(store, policy, version, platform, sources, *, retry=None):
    """Receive selected notification tabs under the caller's topic lease."""
    if not sources or set(sources) != set(selected_sources(policy,platform,sources)) or store.policy()[0]!=version:
        raise ValueError("通知平台或接收范围已变化")
    if platform == "zhihu":
        return receive_zhihu(store, policy, version, sources)
    account = retry or resolve_account(store, policy)
    counts = {}
    for kind in sources:
        payload = {"kind": kind, "notification_source": kind, "account_id": account, "intake_version":version}
        if retry:
            check_running(store)
            if retry_account(store, policy) != account:
                check_running(store, web=True)
            result = browser(store, "account", {**payload, "resume_probe": True, "readonly_inventory": "notifications"})
        else:
            result = browser(store, "inbox", payload)
        if result.get("account_id") != account or result.get("notification_source") != kind or not isinstance(result.get("items"), list):
            raise ValueError("桌面端未确认通知来源与账号，请刷新 Desktop 后重试")
        if store.policy()[0] != version:
            raise ValueError("接收期间规则已变化，请刷新后重试")
        items = result["items"]
        observed = observation_time()
        for item in items:
            item.update(platform_fields(item, observed))
            identity = item.get("id")
            if not isinstance(identity, str) or not identity:
                raise ValueError("通知条目缺少标识")
            if kind == "reply" and item.get("note_id") and item.get("sender_id"):
                item["thread_id"] = json.dumps([item["sender_id"],item["note_id"]])
            item["notification_key"] = identity
            if identity.startswith("["):
                item["id"] = "notification:" + hashlib.sha256(identity.encode()).hexdigest()
        read_items(store, kind, account, items, auto=False, day=local_day(policy))
        counts[kind] = len(items)
    return counts


def receive_zhihu(store, policy, version, sources=SOURCES):
    from .readiness import web_block_reason
    with store.connection() as db:
        reason = web_block_reason(db)
    if reason:
        raise ValueError(reason)
    result = browser(store, "account", {"readonly_inventory": "zhihu_notifications", "intake_version":version, "notification_sources": list(sources), "resume_probe": True})
    account, groups = result.get("platform_identity"), result.get("groups")
    if result.get("notification_platform") != "zhihu" or not isinstance(account, str) or not account:
        raise ValueError("请刷新桌面端，并在当前业务账号中登录知乎")
    if not isinstance(groups, dict) or set(groups) != set(sources):
        raise ValueError("知乎通知分类未完整返回")
    check_running(store)
    if store.policy()[0] != version:
        raise ValueError("接收期间规则已变化，请重新接收")
    observed = observation_time()
    for items in groups.values():
        if not isinstance(items, list):
            raise ValueError("知乎通知列表格式错误")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                raise ValueError("知乎通知缺少标识")
            item["notification_key"] = item["id"]
            item["id"] = hashlib.sha256(json.dumps([account, item["id"]]).encode()).hexdigest()
            item.update(platform_fields(item, observed))
    day = local_day(policy)
    for source, items in groups.items():
        read_items(store, source, account, items, auto=False, day=day, platform="zhihu")
    return {source: len(items) for source, items in groups.items()}


def receive_selected(store,policy,version,sources):
    """Persist the authorized public categories before any decisions for this pass."""
    for platform in policy["notification_platforms"]:
        selected = selected_sources(policy,platform,sources)
        if selected:
            check_running(store, web=True)
            counts = receive_locked(
                store,
                policy,
                version,
                platform,
                selected,
            )
            store.progress(
                "平台通知已接收",
                {"platform": platform, "counts": counts},
            )

def scheduled(store, policy, day, version, *, sources=None):
    from .message_review import (
        execute_approved_notifications,
        prepare_notifications,
    )
    receive_selected(store,policy,version,sources)
    prepared = prepare_notifications(
        store,
        policy,
        day,
        version,
        sources=sources,
    )
    executed = execute_approved_notifications(
        store,
        policy,
        day,
        version,
        sources=sources,
    )
    return f"{prepared}；{executed}"

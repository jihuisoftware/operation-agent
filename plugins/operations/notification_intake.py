"""Manually receive the three notification tabs into the bound account inbox."""
import hashlib
import json
import time
import uuid

from .message_time import observation_time, platform_fields
from .messages import read_items
from .policy import local_day
from .interaction.authorization import automated_platforms, selected as selected_sources
from .workflow import browser, resolve_account
from .workspace_execution import check_running

SOURCES = ("reply", "reaction", "follow")


def retry_account(store, policy, platform="xiaohongshu"):
    """A manual read can recheck login without authorizing any paused writes."""
    from .execution_pause import block
    from .execution_preflight import recoverable

    with store.connection() as db:
        stopped = block(store, db)
        if not stopped or not recoverable(stopped):
            return None
        if platform in ("zhihu", "weibo"):
            return True
        # A new read targets the current binding, even if an old command never
        # passed login discovery and its receipt contains no command or user ID.
        account = policy["account_id"] or stopped.get("account_id")
        account = _bound_account(store, db, account)
        if not account:
            raise ValueError("请先到「运营平台」检查小红书登录，确认收件账号")
        return account


def _read_after_pause(store, policy, payload):
    from .execution_pause import block
    from .execution_resume import _check_probe

    check_running(store)
    receipt = {"block_before": block(store), "started": time.time()}
    if receipt["block_before"] and retry_account(store, policy) != payload["account_id"]:
        raise ValueError("当前收件账号或网页状态已变化，请重新接收")
    # Desktop verifies the live account before opening the specified notification tab.
    result = browser(store, "account", {**payload, "resume_probe": True, "readonly_inventory": "notifications"})
    if result.get("state") != "logged_in" or result.get("account_id") != payload["account_id"]:
        raise ValueError("未能确认小红书收件账号，请到「运营平台」检查登录")
    with store.connection() as db:
        _check_probe(store, db, receipt, result)
        _bound_account(store, db, payload["account_id"])
    return result


def _bound_account(store, db, account):
    from .readiness import web_block_reason
    from .execution_pause import account_key

    check_running(store)
    held = web_block_reason(db)
    if held:
        raise ValueError(held)
    if store.workspace:
        slot = account_key(store, db)
        linked = db.execute("SELECT identity FROM directory.accounts WHERE id=?", (slot,)).fetchone()
        if slot != store.scope["account"] or not linked or (account and linked["identity"] and linked["identity"] != account):
            raise ValueError("收件账号与当前绑定不一致，请重新核对账号")
        return account or linked["identity"]
    return account


def sync(store, *, platform="xiaohongshu"):
    if platform not in ("xiaohongshu", "zhihu", "weibo"):
        raise ValueError("请选择小红书、知乎或微博")
    version, policy = store.policy()
    check_running(store)
    if not policy["enabled"] or policy["paused"]:
        raise ValueError("请启用当前主题计划并解除暂停，再接收平台通知")
    sources = selected_sources(policy, platform)
    if not sources:
        if platform == "weibo":
            raise ValueError("请在运营计划的「日常操作」开启微博和要接收的通知来源")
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
        if platform == "weibo":
            from .weibo_notifications import receive
            return receive(store, policy, version, sources)
        return receive_locked(store, policy, version, platform, sources, retry=retry)
    finally:
        store.release(token)


def receive_locked(store, policy, version, platform, sources, *, retry=None):
    """Receive selected notification tabs under the caller's topic lease."""
    if platform not in automated_platforms(policy) or not sources or set(sources) != set(selected_sources(policy,platform,sources)) or store.policy()[0]!=version:
        raise ValueError("通知平台或接收范围已变化")
    if platform == "zhihu":
        return receive_zhihu(store, policy, version, sources)
    account = retry or resolve_account(store, policy)
    counts = {}
    for kind in sources:
        payload = {"kind": kind, "notification_source": kind, "account_id": account, "intake_version":version}
        if retry:
            result = _read_after_pause(store, policy, payload)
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
    for platform in automated_platforms(policy):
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

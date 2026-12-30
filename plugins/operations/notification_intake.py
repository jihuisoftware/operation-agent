"""Receive public notifications in a manual or scheduled topic pass."""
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
    result = browser(store, "account", {**payload, "resume_probe": True, "readonly_inventory": "notifications",
                                        "notification_pause": _pause_key(receipt["block_before"])})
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
        from .site_notifications import sync as sync_site
        return sync_site(store, platform)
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
    account = retry or policy["account_id"]
    if not account:
        with store.connection() as db:
            account = _bound_account(store, db, "")
    if not account:
        account = resolve_account(store, policy)
    return _receive_xhs(store, policy, version, sources, account, retry)


def _receive_xhs(store, policy, version, sources, account, retry):
    counts = {}
    for index, kind in enumerate(sources):
        payload = {"kind": kind, "notification_source": kind, "account_id": account, "intake_version": version,
                   "notification_started": time.time()}
        if not index:
            payload["notification_sources"] = list(sources)
        if retry:
            result = _read_after_pause(store, policy, payload)
        else:
            result = browser(store, "inbox", payload)
        if result.get("account_id") != account:
            raise ValueError("收件账号已变化，请重新核对账号")
        if store.policy()[0] != version:
            raise ValueError("接收期间规则已变化，请刷新后重试")
        if not index and "notification_counts" in result:
            return _batch_counts(result, sources)
        if result.get("notification_source") != kind or not isinstance(result.get("items"), list):
            raise ValueError("桌面端未确认通知来源与账号，请刷新 Desktop 后重试")
        items = _normalize(kind, result["items"])
        read_items(store, kind, account, items, auto=False, day=local_day(policy))
        counts[kind] = len(items)
    return counts


def _batch_counts(result, sources):
    counts, failures = result["notification_counts"], result.get("failures")
    if (not isinstance(counts, dict) or not isinstance(failures, dict)
            or set(counts) & set(failures) or set(counts) | set(failures) != set(sources)
            or any(type(count) is not int or count < 0 for count in counts.values())
            or any(not isinstance(reason, str) or not reason for reason in failures.values())):
        raise ValueError("小红书通知栏目回执不完整，请重新接收")
    if failures:
        warning = "；".join(failures.values())
        if not counts:
            raise ValueError(warning)
        return {**counts, "warning": warning}
    return counts


def _normalize(kind, items):
    observed = observation_time()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise ValueError("通知条目缺少标识")
        item.update(platform_fields(item, observed))
        identity = item["id"]
        if kind == "reply" and item.get("note_id") and item.get("sender_id"):
            item["thread_id"] = json.dumps([item["sender_id"], item["note_id"]])
        item["notification_key"] = identity
        if identity.startswith("["):
            item["id"] = "notification:" + hashlib.sha256(identity.encode()).hexdigest()
    return items


def _pause_key(reason):
    return hashlib.sha256(json.dumps(reason, sort_keys=True).encode()).hexdigest()


def save_tab(store, body):
    source, account, items = body.get("source"), body.get("account_id"), body.get("items")
    if source not in SOURCES or not isinstance(account, str) or not account or not isinstance(items, list):
        raise ValueError("通知来源、账号或列表格式无效")
    version, policy = store.policy()
    if source not in selected_sources(policy, "xiaohongshu"):
        raise ValueError("当前计划未授权该通知栏目")
    read_items(store, source, account, _normalize(source, items), auto=False, day=local_day(policy),
               notification_check=(body["id"], body["worker"], version))
    return {"count": len(items)}


def verify_tab(store, db, source, account, check):
    from .batch_cancellation import payload_cancelled
    from .business_run import active
    from .execution_pause import block
    from .execution_resume import _check_probe

    command_id, worker, version = check
    command = db.execute(
        "SELECT * FROM commands WHERE id=? AND worker=? AND state='running' AND expires>?",
        (command_id, worker, time.time()),
    ).fetchone()
    if not command or not active(store, db) or payload_cancelled(db, command):
        raise ValueError("收件任务已结束或执行窗口不匹配")
    payload = json.loads(command["payload"])
    probe = command["kind"] == "account" and payload.get("readonly_inventory") == "notifications"
    if not (probe or command["kind"] == "inbox") or source not in payload.get("notification_sources", []):
        raise ValueError("执行任务未授权该通知栏目")
    if not _matches_plan(store, db, payload, account, version):
        raise ValueError("收件账号、来源或运营计划已变化")
    from .execution_pause import dispatch_block
    stopped = block(store, db) if probe else dispatch_block(store, db)
    if (probe and payload.get("notification_pause") != _pause_key(stopped)) or (not probe and stopped):
        raise ValueError("收件期间账号中断状态发生变化，请重新核验")
    _bound_account(store, db, account)
    _check_probe(store, db, {"block_before": block(store, db), "started": payload["notification_started"]}, {"account_id": account})


def _matches_plan(store, db, payload, account, version):
    return (payload.get("account_id") == account and payload.get("intake_version") == version
            and db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0] == version
            and (not store.workspace or payload.get("run_epoch") == store.scope["run_epoch"]))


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
    from .scheduled_inboxes import receive
    details, attention = receive(store, policy, day, version, sources)
    if details and automated_platforms(policy):
        from .login_status import catalog
        from .readiness import login_problems
        rows = {row["id"]: row for row in catalog(store)["platforms"]}
        problems = list(login_problems("dm", policy, rows))
        if problems:
            return {"state": "needs_attention", "inbox_detail": "；".join([*details, *problems])}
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
    detail = "；".join([*details, prepared, executed])
    if attention:
        return {"state": "needs_attention", "inbox_detail": detail}
    return detail

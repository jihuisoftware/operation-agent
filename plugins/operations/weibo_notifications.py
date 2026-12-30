"""Manual Weibo intake through the account's Desktop worker."""

import hashlib
import json
import re

from . import messages
from .message_time import observation_time, platform_fields
from .policy import local_day
from .workflow import browser
from .workspace_execution import check_running


def normalize(result, sources):
    from .site_delivery import target
    if not isinstance(result, dict) or result.get("notification_platform") != "weibo":
        raise ValueError("微博通知返回格式无效")
    account = result.get("platform_identity")
    groups = result.get("groups")
    if not isinstance(account, str) or not re.fullmatch(r"[0-9]{1,24}", account):
        raise ValueError("无法确认微博账号，请在「运营平台」登录微博")
    if not isinstance(groups, dict) or not groups or not set(groups).issubset(sources):
        raise ValueError("未识别已授权的微博通知分类，请检查微博消息页")
    observed = observation_time()
    for source, items in groups.items():
        if not isinstance(items, list):
            raise ValueError("微博通知列表格式无效")
        unique = {}
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not item["id"]
                or not isinstance(item.get("text"), str)
            ):
                raise ValueError("微博通知缺少标识或正文")
            identity = hashlib.sha256(
                json.dumps([account, source, item["id"]]).encode()
            ).hexdigest()
            unique[identity] = {
                "id": identity,
                "text": item["text"][:2000],
                **target(item, "weibo", source), **platform_fields(item, observed),
            }
        groups[source] = list(unique.values())
    return account, groups


def receive(store, policy, version, sources):
    slot = store.scope["account"]
    _check(store, version, slot)
    with store.workspace.connection() as db:
        previous = db.execute(
            "SELECT data FROM preferences WHERE id=?",
            ("notification-identity:weibo:" + slot,),
        ).fetchone()
    result = browser(store, "account", {
        "readonly_inventory": "weibo_notifications",
        "notification_sources": list(sources),
        "expected_uid": previous[0] if previous else "",
        "intake_version": version,
        "resume_probe": True,
    })
    account, groups = normalize(result, sources)
    missing = result.get("missing", [])
    if not isinstance(missing, list) or not all(isinstance(label, str) for label in missing):
        raise ValueError("微博通知栏目格式无效")
    _check(store, version, slot)
    day = local_day(policy)
    for source, items in groups.items():
        messages.read_items(
            store, source, account, items, auto=False, day=day, platform="weibo"
        )
    counts = {source: len(items) for source, items in groups.items()}
    if missing:
        counts["warning"] = "未能核对" + "、".join(missing) + "，请在微博查看"
    return counts


def _check(store, version, slot):
    from .readiness import web_block_reason

    store.renew()
    check_running(store)
    with store.connection() as db:
        held = web_block_reason(db)
        if held:
            raise ValueError(held)
    if (
        store.policy()[0] != version
        or store.workspace.resolve(store.scope["business_id"], store.scope["id"])[
            "account"
        ]
        != slot
    ):
        raise ValueError("接收期间账号或运营计划发生变化，请重新接收")

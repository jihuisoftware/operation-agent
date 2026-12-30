"""Public notification reads for registered, signed-in webviews."""
import hashlib
import json
import re
import uuid
from urllib.parse import urlsplit

from . import login_status, web_control
from .business_run import active
from .message_time import observation_time, platform_fields
from .policy import local_day, notification_sources
from .workspace_execution import check_running

STATIC = {"xiaohongshu", "zhihu", "weibo"}
SITES = {key: (name, url) for key, name, url in login_status.PLATFORMS if key not in STATIC}


def site_id(platform):
    return isinstance(platform, str) and (
        platform in SITES or re.fullmatch(r"manual-[a-f0-9]{32}", platform) is not None
    )


def validate_selection(db, platforms):
    if not isinstance(platforms, list) or any(not isinstance(key, str) for key in platforms):
        return False
    if len(set(platforms)) != len(platforms):
        return False
    extra = set(platforms) - STATIC - SITES.keys()
    if not extra:
        return True
    from .manual_platforms import pages
    known = {page["id"] for slot in db.execute("SELECT id FROM accounts")
             for page in pages(db, slot[0]) if not page.get("needs_home_confirmation")}
    return extra <= known and all(site_id(key) for key in extra)


def binding(store, db, site):
    if not store.workspace or not site_id(site) or not active(store, db):
        raise ValueError("请选择当前业务中已登录的平台")
    slot = web_control.scope_account(store, db)
    if slot != store.scope["account"]:
        raise ValueError("业务账号已变化")
    if site in SITES:
        name, url = SITES[site]
    else:
        page = login_status.manual_sites(store, db).get(site)
        if not page:
            raise ValueError("该平台已移除或需重新确认首页")
        name, url = page["name"], page["url"]
    return {"name": name, "origin": "https://" + urlsplit(url).netloc, "identity": login_identity(db, slot, site)}


def login_identity(db, slot, site):
    row = db.execute("SELECT record,evidence FROM directory.account_logins WHERE account_id=? AND platform=?",
                     (slot, site)).fetchone()
    evidence = json.loads(row["evidence"]) if row and row["evidence"] else {}
    if evidence.get("state") != "logged_in" or json.loads(row["record"])["state"] == "verification":
        raise ValueError("请先在「运营平台」登录并完成安全验证")
    identity = evidence.get("account_id", "")
    selected = db.execute("SELECT data FROM directory.preferences WHERE id='pull_platforms'").fetchone()
    if not selected or site not in json.loads(selected[0]):
        raise ValueError("请先在「接收平台通知」中勾选该平台")
    return identity


def verify(store, db, site, version, account):
    if db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0] != version:
        raise ValueError("收件规则已变更")
    current = binding(store, db, site)
    if current["identity"] and current["identity"] != account:
        raise ValueError("收件平台的登录账号已变化")
    if web_control.block_reason(db):
        raise ValueError("网页已被接管，停止收件")
    return current


def normalize(result, site, sources, name):
    from .site_delivery import target
    if not isinstance(result, dict) or result.get("notification_platform") != site:
        raise ValueError("网页回执与平台不符")
    account, groups = result.get("platform_identity"), result.get("groups")
    if not isinstance(account, str) or not re.fullmatch(r"[\w.@-]{1,128}", account):
        raise ValueError("无法核对平台登录账号")
    if not isinstance(groups, dict) or not groups or not set(groups) <= set(sources):
        raise ValueError("未核实通知栏目或超出接收范围")
    observed = observation_time()
    normalized = {}
    for source, items in groups.items():
        if not isinstance(items, list) or len(items) > 200:
            raise ValueError("通知列表格式错误")
        unique = {}
        for item in items:
            if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip()
                                                    for k in ("id", "text")):
                raise ValueError("通知缺少标识或正文")
            if any(not isinstance(item.get(key) or "", str) for key in ("time_label", "time_absolute")):
                raise ValueError("无效的通知时间")
            key = hashlib.sha256(json.dumps([site, account, source, item["id"]]).encode()).hexdigest()
            unique[key] = {"id": key, "text": item["text"][:2000], "platform_name": name,
                           **target(item, site, source), **platform_fields(item, observed)}
        normalized[source] = list(unique.values())
    return account, normalized


def sync(store, site):
    from .workflow import browser
    from .messages import read_items

    version, policy = store.policy()
    check_running(store)
    if not policy["enabled"] or policy["paused"]:
        raise ValueError("请先启用当前主题并解除暂停")
    sources = [key for key in notification_sources(policy) if policy["modules"]["follow" if key == "follow" else "dm"]]
    if not sources:
        raise ValueError("请先在日常操作开启需要接收的通知来源")
    with store.connection() as db:
        scope = binding(store, db, site)
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError("当前主题有任务在运行，请稍后再试")
    try:
        web_control.release_for_task(store)
        check_running(store, web=True)
        result = browser(store, "account", {
            "readonly_inventory": "site_notifications", "platform": site, "site_origin": scope["origin"],
            "expected_identity": scope["identity"], "notification_sources": sources, "intake_version": version,
        })
        identity, groups = normalize(result, site, sources, scope["name"])
        if scope["identity"] and scope["identity"] != identity:
            raise ValueError("平台账号与收件前不一致")
        store.renew()
        check_running(store, web=True)
        for source, items in groups.items():
            read_items(store, source, identity, items, auto=False, day=local_day(policy),
                       platform=site, site_version=version)
        counts = {key: len(items) for key, items in groups.items()}
        if set(groups) != set(sources):
            counts["warning"] = "仅读取已核实的通知栏目，其他栏目未确认"
        return counts
    finally:
        store.release(token)



def check(store, body):
    import time
    from .batch_cancellation import payload_cancelled
    with store.connection() as db:
        row = db.execute("SELECT * FROM commands WHERE id=? AND worker=? AND kind='account' "
                         "AND state='running' AND expires>?", (body["id"], body["worker"], time.time())).fetchone()
        if not row or payload_cancelled(db, row):
            raise ValueError("收件任务已结束或窗口已变化")
        payload = json.loads(row["payload"])
        site = payload.get("platform")
        scheduled = "scheduled_read" in payload
        inventory = "weibo_notifications" if scheduled and site == "weibo" else "site_notifications"
        if (payload.get("readonly_inventory") != inventory or site != body["platform"]
                or not store.workspace or payload.get("run_epoch") != store.scope["run_epoch"]
                or web_control.interruption(store, db, payload, writing=False)):
            raise ValueError("平台或网页控制权已变化")
        check_running(store, web=True, db=db)
        if scheduled:
            from .scheduled_inboxes import verify as verify_scheduled
            verify_scheduled(store, db, payload)
            if body["identity"] != payload.get("expected_identity", payload.get("expected_uid")):
                raise ValueError("收件平台的登录账号已变化")
            return {"ok": True}
        scope = verify(store, db, site, payload["policy_version"], body["identity"])
        if payload["site_origin"] != scope["origin"]:
            raise ValueError("平台地址已变化")
    return {"ok": True}

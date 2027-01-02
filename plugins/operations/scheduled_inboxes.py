"""Opt-in public inbox reads in the owning topic's existing notification pass."""

import json
import re
import time

from . import login_status, messages, phone_control, site_notifications, web_control
from .business_run import active
from .policy import local_day, notification_sources, stored_policy
from .session_authority import revision
from .workspace_execution import check_running

NAMES = {key: name for key, name, _ in login_status.PLATFORMS}
STALE = "定时收件范围或登录账号已变化，请重新核对工作计划"


def valid(value, drafts):
    if not isinstance(value, dict) or not isinstance(drafts, list):
        return False
    if not all(isinstance(site, str) and site in value for site in drafts) or len(set(drafts)) != len(drafts):
        return False
    return all(
        (site == "weibo" or site_notifications.site_id(site))
        and isinstance(token, str) and re.fullmatch("[a-f0-9]{64}", token)
        for site, token in value.items()
    )


def binding(store, db, site):
    from .web_automation import digest

    slot = store.scope["account"]
    if site == "weibo":
        identity = site_notifications.login_identity(db, slot, site, require_current=True)
        origin = "https://weibo.com"
        if not re.fullmatch("[0-9]{1,24}", identity):
            raise ValueError("请先核实微博账号")
    else:
        scope = site_notifications.binding(store, db, site, require_current=True)
        identity, origin = scope["identity"], scope["origin"]
    if not re.fullmatch(r"[\w.@-]{1,128}", identity):
        raise ValueError("请先核实站内账号标识")
    messages.check_notification_identity(db, site, slot, identity)
    token = digest([store.scope["business_id"], store.scope["id"], slot, site, origin, identity])
    return {"site": site, "identity": identity, "origin": origin, "binding": token}


def names_for(store, db):
    return {**NAMES, **{site: page["name"] for site, page in login_status.manual_sites(store, db).items()}}


def options(store, db, *, issues=None):
    if not store.workspace or not active(store, db) or web_control.scope_account(store, db) != store.scope["account"]:
        return []
    names = names_for(store, db)
    rows = []
    for site, name in names.items():
        if site in ("xiaohongshu", "zhihu"):
            continue
        try:
            entry = binding(store, db, site)
        except site_notifications.IdentityIssue as exc:
            if issues is not None:
                issues[site] = {"name": name, "reason": exc.reason}
            continue
        except ValueError:
            continue
        rows.append({"name": name, **entry})
    return rows


def validate_changes(store, db, previous, policy):
    added = {site: token for site, token in policy["scheduled_inboxes"].items()
             if previous["scheduled_inboxes"].get(site) != token}
    for site in set(policy["inbox_drafts"]) - set(previous["inbox_drafts"]):
        added[site] = policy["scheduled_inboxes"][site]
    if added:
        available = {row["site"]: row["binding"] for row in options(store, db)}
        if not added.items() <= available.items():
            raise ValueError(STALE)


def sources_for(policy, site, requested=None):
    if not policy["modules"]["dm"]:
        return []
    if site == "weibo" and site not in policy["notification_platforms"]:
        return []
    return [
        source for source in notification_sources(policy)
        if (requested is None or source in requested)
        and (source != "follow" or (policy["modules"]["follow"] and site != "bilibili"))
    ]


def _stamp(store, db, site):
    from .web_automation import digest
    lease = db.execute("SELECT token FROM leases WHERE id='account' AND expires>?", (time.time(),)).fetchone()
    if not lease or (store.lease_token and lease[0] != store.lease_token):
        raise ValueError("定时收件任务已结束")
    return [
        digest(lease[0]),
        revision(db, "binding", store.scope["business_id"]),
        revision(db, "inbox_selection", "manual"),
        revision(db, "scheduled_login", store.scope["account"] + ":" + site),
        web_control.revision(store, db),
        phone_control.revision(store, db),
    ]


def verify(store, db, payload):
    from .batch_cancellation import check

    check(store, db=db)
    if not store.workspace or not active(store, db) or web_control.scope_account(store, db) != store.scope["account"]:
        raise ValueError(STALE)
    site = payload["platform"]
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if not policy["enabled"] or policy["paused"] or version != payload["intake_version"]:
        raise ValueError(STALE)
    if _stamp(store, db, site) != payload["scheduled_read"]:
        raise ValueError(STALE)
    if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
        raise ValueError("运营目标已过期")
    if web_control.block_reason(db) or not set(payload["notification_sources"]) <= set(sources_for(policy, site)):
        raise ValueError(STALE)
    scope = binding(store, db, site)
    if (scope["binding"] != policy["scheduled_inboxes"].get(site)
            or scope["identity"] != payload.get("expected_identity", payload.get("expected_uid"))
            or scope["origin"] != payload["site_origin"]):
        raise ValueError(STALE)


def _request(store, site, version, sources):
    with store.connection() as db:
        db.execute("BEGIN")
        scope = binding(store, db, site)
        payload = {
            "platform": site, "site_origin": scope["origin"], "notification_sources": sources,
            "intake_version": version, "scheduled_read": _stamp(store, db, site),
            "readonly_inventory": "weibo_notifications" if site == "weibo" else "site_notifications",
            "expected_uid" if site == "weibo" else "expected_identity": scope["identity"],
        }
        verify(store, db, payload)
    return payload


def _read(store, site, name, version, sources, day):
    from .workflow import browser
    from .weibo_notifications import normalize

    payload = _request(store, site, version, sources)
    result = browser(store, "account", payload)
    if site == "weibo":
        identity, groups = normalize(result, sources)
    else:
        identity, groups = site_notifications.normalize(result, site, sources, name)
    if identity != payload.get("expected_identity", payload.get("expected_uid")):
        raise ValueError(STALE)
    store.renew()
    check_running(store, web=True)
    messages.initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        verify(store, db, payload)
        added, candidates = messages.record_scheduled(store, db, site, identity, groups, day)
    partial = set(groups) != set(sources) or bool(result.get("missing"))
    return added, partial, [(ident, payload) for ident in candidates]


def receive(store, policy, day, version, requested):
    sites = policy.get("scheduled_inboxes", {})
    if not sites or not store.workspace or not policy["enabled"] or policy["paused"]:
        return [], False
    with store.connection() as db:
        names = names_for(store, db)
    details, batches = [], []
    attention = False
    for site in sites:
        sources = sources_for(policy, site, requested)
        if not sources:
            continue
        check_running(store, web=True)
        name = names.get(site, "已移除的网站")
        try:
            added, partial, candidates = _read(store, site, name, version, sources, day)
            if candidates and site in policy["inbox_drafts"]:
                batches.append(candidates)
            detail = f"{name}新增 {added} 条" + ("，部分栏目未核实" if partial else "")
        except ValueError as error:
            # A local layout failure must not hide a global pause, cancellation or lost lease.
            store.renew()
            check_running(store, web=True)
            if store.policy()[0] != version:
                raise
            detail, partial = f"{name}未完成收件，{error}", True
        attention |= partial
        details.append(detail)
        store.progress(detail, {"platform": site, "needs_attention": partial})
    if batches:
        from .inbox_drafts import prepare
        summary, pending = prepare(store, day, version, batches)
        details.extend(summary)
        attention |= pending
    return details, attention

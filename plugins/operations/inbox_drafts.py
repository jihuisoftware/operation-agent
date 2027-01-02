"""Draft only newly imported public comments under explicit topic and site consent."""

from collections import Counter
import json

from . import inbox_attempts, messages, scheduled_inboxes, site_reply, site_reply_agent
from .business_run import active
from .conversation_owner import require_agent
from .model_errors import ModelServiceUnavailable
from .policy import local_day
from .session_authority import revision
from .web_automation import digest
from .web_control import scope_account
from .workspace_execution import check_running


def identity(store, db, row, policy, request):
    site = row["kind"].partition(":")[0]
    if not active(store, db) or scope_account(store, db) != store.scope["account"]:
        raise messages.Conflict(site_reply.STALE)
    if request is not None:
        scheduled_inboxes.verify(store, db, request)
        if not store.lease_token or json.loads(row["item"]).get("run_id") != store.current_run_id:
            raise messages.Conflict(inbox_attempts.STALE)
        if (request["platform"] != site or site not in policy["inbox_drafts"]
                or "reply" not in request["notification_sources"] or row["status"] != "manual"):
            raise messages.Conflict(site_reply.STALE)
        require_agent(store, db, row)
    if (not policy["enabled"] or policy["paused"] or "reply" not in scheduled_inboxes.sources_for(policy, site)
            or (policy["deadline"] and local_day(policy) > policy["deadline"][:10])):
        raise messages.Conflict("请先启用当前主题并开启对应平台的评论通知")
    live = scheduled_inboxes.binding(store, db, site)
    if row["slot"] != store.scope["account"] or row["account"] != live["identity"]:
        raise messages.Conflict(site_reply.STALE)
    if site.startswith("manual-") and row["account"].startswith("web-"):
        raise messages.Conflict("请先核实站内账号标识")
    book = (store.scope["id"], row["slot"], site, digest(row["account"]))
    stamp = [
        store.scope["run_epoch"], live["binding"], revision(db, "binding", store.scope["business_id"]),
        revision(db, "scheduled_login", row["slot"] + ":" + site),
        revision(db, "inbox_selection", "manual"),
    ]
    return book, stamp


def _draft(store, day, ident, request):
    with store.connection() as db:
        db.execute("BEGIN")
        row = messages.lookup(store, db, ident)
        review = site_reply.review_for(store, db, row, request=request)
        if review.state != "available" or review.draft:
            raise messages.Conflict(site_reply.STALE)
    return site_reply_agent.execute(store, review, day, store.current_run_id, "")


def prepare(store, day, version, batches):
    """One turn per new comment. Rotate sites before taking a second comment from one."""
    from .inbox_rotation import select

    if not batches:
        return [], False
    store.renew()
    check_running(store, web=True)
    current, policy = store.policy()
    if current != version:
        raise messages.Conflict(site_reply.STALE)
    counts = Counter()
    total = sum(len(batch) for batch in batches)
    for ident, request in select(store, policy, batches, inbox_attempts.LIMIT):
        store.renew()
        check_running(store, web=True)
        try:
            state = _draft(store, day, ident, request)
        except (ValueError, KeyError, ModelServiceUnavailable):
            store.renew()
            check_running(store, web=True)
            if store.policy()[0] != version:
                raise messages.Conflict(site_reply.STALE) from None
            state = "manual"
        counts[state] += 1
    manual = total - counts["suggested"] - counts["question"]
    detail = f"新评论已拟稿 {counts['suggested']} 条，需补充事实 {counts['question']} 条，留待人工处理 {manual} 条"
    store.progress(detail)
    return [detail], bool(manual or counts["question"])

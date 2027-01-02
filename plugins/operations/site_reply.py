"""Topic-private reply advice for a single reviewed website comment. Never a delivery plan."""

from dataclasses import dataclass
import json
import re
import time
from uuid import uuid4

from . import messages, site_answers, site_reply_checks, web_control
from .lesson_privacy import sensitive
from .policy import local_day, now_iso, stored_policy
from .web_automation import digest

OPERATIONS = {
    **site_answers.OPERATIONS,
    **site_reply_checks.OPERATIONS,
    "site_send": {"confirmed"},
    "site_recover": {"proof"},
    "site_suggest": {"confirmed", "fact"},
    "site_review": {"text"},
    "site_copy": set(),
    "site_discard": set(),
}
STALE = "评论、登录账号、草稿或接管状态已变化，请重新打开原消息核对"
KIND = "site_reply_draft"


@dataclass(frozen=True)
class Review:
    ident: str
    message: str
    text: str
    version: int
    policy: dict
    owner: str
    scope: str
    token: str
    state: str
    draft: dict
    book: tuple
    request: dict | None = None
    reply_block: str | None = None


def _identity(store, db, row, site, policy):
    from .session_authority import revision
    from .web_notification_lessons import comment_access

    book, actor, stamp = site_answers.account(store, db, site)
    if row["slot"] != book[1] or row["account"] != actor:
        raise messages.Conflict(STALE)
    # Local reconciliation must remain possible if the operator stops intake.
    if row["status"] != "site_checking":
        comment_access(store, db, policy, site, actor)
        if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
            raise messages.Conflict("运营计划已过期")
    return book, [*stamp, revision(db, "inbox_selection", "manual")]


def key(ident):
    return "site-reply:" + ident


def draft_owner(store, row, site, text):
    return digest(
        [
            store.scope["business_id"],
            row["topic"],
            site,
            row["slot"],
            row["account"],
            row["id"],
            row["target"],
            row["created"],
            text,
        ]
    )


def list_states(store, db, rows):
    """Only project status, never draft text or review authority into an account listing."""
    targets = {
        key(row["id"]): row for row in rows
        if row["topic"] == store.scope["id"] and row["kind"].endswith(":reply")
        and not row["kind"].startswith("zhihu:") and row["status"] in ("manual", "working")
    }
    if not targets:
        return {}
    records = db.execute(
        "SELECT id,json_extract(data,'$.owner'),json_extract(data,'$.state') FROM objects "
        "WHERE kind=? AND id IN (SELECT value FROM json_each(?))",
        (KIND, json.dumps(list(targets))),
    )
    states = {}
    for record, owner, state in records:
        row = targets[record]
        if state in ("suggested", "question", "reviewed") and owner == draft_owner(
            store, row, row["kind"].partition(":")[0], json.loads(row["item"]).get("text")
        ):
            states[row["id"]] = state
    return states


def _review_token(store, db, row, scope, draft, state):
    parts = [scope, draft.get("nonce"), state]
    # Manual browsing can change what has already been sent, even if the same account returns.
    if state == "reviewed" and json.loads(row["item"]).get("reply_target"):
        parts.extend([web_control.revision(store, db), bool(web_control.block_reason(db))])
    return digest(parts)


def public_comment(text):
    return isinstance(text, str) and 1 <= len(text.strip()) <= 2000 and not sensitive(text, keyword=True)


def _in_flight(db, draft):
    # The scheduler can retain its lease after the individual stage ends.
    run = draft.get("run_id")
    return db.execute("""SELECT 1 FROM leases WHERE id='account' AND token=? AND expires>?
                         AND (? IS NULL OR EXISTS (SELECT 1 FROM runs WHERE id=? AND state='running'))""",
                      (draft["lease"], time.time(), run, run)).fetchone() is not None


def review_for(store, db, row, *, request=None):
    site, _, kind = row["kind"].partition(":")
    if (
        not store.workspace
        or not re.fullmatch("manual-[a-f0-9]{32}|weibo|douyin|wechat|bilibili", site)
        or kind != "reply"
        or row["topic"] != store.scope["id"]
        or row["status"] not in ("manual", "working", "site_checking")
        or row["action_id"]
        or row["state"] != row["status"]
    ):
        raise messages.Conflict(STALE)
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if request is not None or not site.startswith("manual-"):
        from .inbox_drafts import identity as inbox_identity
        book, identity = inbox_identity(store, db, row, policy, request)
    else:
        book, identity = _identity(store, db, row, site, policy)
    text = json.loads(row["item"]).get("text")
    if not public_comment(text):
        raise ValueError("评论可能包含敏感信息，请人工处理")
    ident = row["id"]
    owner = draft_owner(store, row, site, text)
    saved = db.execute("SELECT data FROM objects WHERE id=? AND kind=?", (key(ident), KIND)).fetchone()
    draft = json.loads(saved[0]) if saved else {}
    if draft.get("owner") != owner:
        draft = {}
    state = draft.get("state", "available")
    if state == "observed":
        state = "checking"
    if (row["status"] == "site_checking") != (state == "checking"):
        raise messages.Conflict("原评论和待核对草稿不一致，请先在网站核对，勿重新提交")
    # Taking the comment revokes the outstanding generation. The operator
    # may start writing immediately, even while the provider is returning.
    if state == "pending" and (row["status"] == "working" or not _in_flight(db, draft)):
        state = "available"
    message = messages.present(row)["revision"]
    scope = digest([str(store.workspace.root), owner, message, version, identity])
    token = _review_token(store, db, row, scope, draft, state)
    from .portable_site_replies import review_block

    blocked = review_block(db, row, book) if state == "reviewed" else None
    if blocked:
        # Resolving a transfer cannot turn an old, blocked review into a send confirmation.
        token = digest([token, blocked])
    return Review(ident, message, text, version, policy, owner, scope, token, state, draft, book, request, blocked)


def _send_offer(store, db, row, current):
    from .execution.site_reply_quota import snapshot
    from .site_reply_receipts import handle

    if blocked := web_control.block_reason(db) or current.reply_block:
        return {"send_blocked": blocked}
    fields = {}
    if current.book[2].startswith("manual-"):
        quota = snapshot(store, db, row, current)
        fields["shared_reply_quota"] = quota
        if quota["used"] >= quota["limit"]:
            return fields
    return {**fields, "can_send": True, "approval_receipt": handle(current)}


def offer(store, db, row):
    if row["status"] not in ("manual", "working", "site_checking") or row["action_id"]:
        return None
    try:
        current = review_for(store, db, row)
    except ValueError as error:
        return {"state": "unavailable", "reason": str(error)}
    if current.state == "pending":
        return {"state": "pending"}
    result = {"state": current.state, "text": current.draft.get("text", ""), "review": current.token}
    from .site_delivery import can_send
    if can_send(row, current):
        result.update(_send_offer(store, db, row, current))
    custom = current.book[2].startswith("manual-")
    if custom:
        from .site_reply_recovery import offer as recovery_offer

        if prior := recovery_offer(store, db, row, current):
            result["previous_reply"] = prior
    if current.state == "reviewed" and custom:
        result["can_report"] = True
    if current.state == "checking":
        result["reported_at"] = current.draft["reported_at"]
        result["observation"] = current.draft.get("observation")
    from .site_comment_origin import reference

    if ref := reference(current, row):
        result["origin"] = ref
    if custom and current.state in ("available", "question", "reviewed"):
        result["answer"] = site_answers.offer(db, current)
    if current.state in ("available", "question") and row["status"] == "manual":
        from .model_budget_ledger import TokenBudgetReached, budget_days

        try:
            budget_days(store, db, current.policy, enforce=True)
        except TokenBudgetReached as error:
            result["reason"] = str(error)
    return result


def _load(store, db, ident, request=None):
    return review_for(store, db, messages.lookup(store, db, ident), request=request)


def _expected(store, db, ident, body):
    current = _load(store, db, ident)
    if current.message != body["revision"] or current.token != body["review"]:
        raise messages.Conflict(STALE)
    return current


def save(store, db, review, state, **fields):
    from .collection_ledger import write

    if state == "reviewed":
        fields["reviewed_at"] = now_iso()
    write(
        store, db, KIND, key(review.ident), dict(state=state, owner=review.owner, nonce=uuid4().hex, **fields)
    )


def active_request(store, db, review, run):
    if run != store.current_run_id:
        raise messages.Conflict(STALE)
    current = _load(store, db, review.ident, review.request)
    if current.scope != review.scope or current.state != "pending" or current.draft["run_id"] != run:
        raise messages.Conflict(STALE)


def safe_text(value, maximum):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > maximum
        or sensitive(value, keyword=True)
    ):
        raise ValueError("文字为空、过长或可能包含敏感信息，请人工核对")
    return value.strip()


def _local(store, db, review, body):
    operation = body["operation"]
    if operation == "site_copy" and review.state == "reviewed":
        return {"text": review.draft["text"]}
    if operation == "site_discard" and review.state in ("suggested", "question", "reviewed"):
        save(store, db, review, "available")
    elif operation == "site_review" and review.state in ("suggested", "reviewed"):
        save(store, db, review, "reviewed", text=safe_text(body["text"], 500))
    else:
        raise messages.Conflict(STALE)
    return {"ok": True}


def handle(store, ident, body):
    from .message_storage import initialize

    action = body["operation"]
    if set(body) != {"operation", "revision", "review"} | OPERATIONS[action]:
        raise ValueError("网站评论拟稿请求无效")
    initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        review = _expected(store, db, ident, body)
        if action == "site_recover":
            from .site_reply_recovery import start
            return start(store, db, review, body["proof"])
        if action == "site_send":
            from .site_delivery import send
            return send(store, db, review, body)
        if not review.book[2].startswith("manual-") and action in (site_answers.OPERATIONS | site_reply_checks.OPERATIONS):
            raise messages.Conflict("此平台仅支持拟稿与本地复核")
        if action in site_reply_checks.OPERATIONS:
            return site_reply_checks.change(store, db, review, body)
        if action in site_answers.OPERATIONS:
            return site_answers.apply(store, db, review, body)
        if action != "site_suggest":
            return _local(store, db, review, body)
        from .conversation_owner import require_agent

        require_agent(store, db, messages.lookup(store, db, ident))
        if review.state not in ("available", "question") or body["confirmed"] is not True:
            raise messages.Conflict("请先确认仅让助手为本条评论拟稿")
        fact = safe_text(body["fact"], 300) if body["fact"] != "" or review.state == "question" else ""
    from .site_reply_agent import suggest

    return suggest(store, review, fact)


def reserve(store, db, review, run):
    from .execution_pause import guard
    from .model_budget_ledger import running_stage

    guard(store, web=True, db=db)
    if run != store.current_run_id or (run is not None and not running_stage(store, db)):
        raise messages.Conflict(STALE)
    if _load(store, db, review.ident, review.request).token != review.token:
        raise messages.Conflict(STALE)
    save(store, db, review, "pending", lease=store.lease_token, run_id=run)
    if review.request is not None:
        from .inbox_attempts import reserve as reserve_slot
        from .inbox_rotation import advance
        reserve_slot(db, review, run)
        advance(store, db, review)

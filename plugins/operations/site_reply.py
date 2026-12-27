"""Topic-private reply advice for a single reviewed website comment. Never a delivery plan."""

from dataclasses import dataclass
import json
import re
import time
from uuid import uuid4

from . import messages
from .lesson_privacy import sensitive
from .policy import local_day, stored_policy
from .web_automation import digest

OPERATIONS = {
    "site_suggest": {"confirmed", "fact"},
    "site_review": {"text"},
    "site_copy": set(),
    "site_discard": set(),
}
STALE = "评论、登录账号或草稿已变化，请重新打开原消息"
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


def _identity(store, db, row, site, policy):
    from .manual_platforms import selected_topic
    from .session_authority import revision
    from .web_notification_lessons import comment_access

    if not selected_topic(store, db) or row["slot"] != store.scope["account"]:
        raise messages.Conflict(STALE)
    slot, account = row["slot"], row["account"]
    comment_access(store, db, policy, site, account)
    login = db.execute(
        "SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?", (slot, site)
    ).fetchone()
    record = json.loads(login[0]) if login else {}
    if (
        not account
        or account.startswith("web-")
        or record.get("state") != "logged_in"
        or record.get("account_id") != account
        or not 0 <= time.time() - record.get("checked", 0) < 900
    ):
        raise messages.Conflict("请先在运营平台检查本站登录，并确认与原收件账号一致")
    if policy["deadline"] and local_day(policy) > policy["deadline"][:10]:
        raise messages.Conflict("运营计划已过期")
    return [
        store.scope["run_epoch"],
        revision(db, "binding", store.scope["business_id"]),
        revision(db, "manual_login", slot + ":" + site),
        revision(db, "topic_review", row["topic"]),
        revision(db, "inbox_selection", "manual"),
    ]


def key(ident):
    return "site-reply:" + ident


def _review(store, db, row):
    site, _, kind = row["kind"].partition(":")
    if (
        not store.workspace
        or not re.fullmatch("manual-[a-f0-9]{32}", site)
        or kind != "reply"
        or row["topic"] != store.scope["id"]
        or row["status"] not in ("manual", "working")
        or row["action_id"]
        or row["state"] != row["status"]
    ):
        raise messages.Conflict(STALE)
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    identity = _identity(store, db, row, site, policy)
    text = json.loads(row["item"]).get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000 or sensitive(text, keyword=True):
        raise ValueError("评论可能包含敏感信息，请人工处理")
    ident = row["id"]
    owner = digest(
        [
            store.scope["business_id"],
            row["topic"],
            site,
            row["slot"],
            row["account"],
            ident,
            row["target"],
            row["created"],
            text,
        ]
    )
    saved = db.execute("SELECT data FROM objects WHERE id=? AND kind=?", (key(ident), KIND)).fetchone()
    draft = json.loads(saved[0]) if saved else {}
    if draft.get("owner") != owner:
        draft = {}
    state = draft.get("state", "available")
    if (
        state == "pending"
        and not db.execute(
            "SELECT 1 FROM leases WHERE id='account' AND token=? AND expires>?", (draft["lease"], time.time())
        ).fetchone()
    ):
        state = "available"
    message = messages.present(row)["revision"]
    scope = digest([str(store.workspace.root), owner, message, version, identity])
    token = digest([scope, draft.get("nonce"), state])
    return Review(ident, message, text, version, policy, owner, scope, token, state, draft)


def offer(store, db, row):
    if row["status"] not in ("manual", "working") or row["action_id"]:
        return None
    try:
        current = _review(store, db, row)
    except ValueError as error:
        return {"state": "unavailable", "reason": str(error)}
    if current.state == "pending":
        return {"state": "pending"}
    if current.state == "available" and row["status"] == "working":
        return None
    result = {"state": current.state, "text": current.draft.get("text", ""), "review": current.token}
    if current.state in ("available", "question") and row["status"] == "manual":
        from .model_budget_ledger import TokenBudgetReached, budget_days

        try:
            budget_days(store, db, current.policy, enforce=True)
        except TokenBudgetReached as error:
            result["reason"] = str(error)
    return result


def _load(store, db, ident):
    return _review(store, db, messages.lookup(store, db, ident))


def _expected(store, db, ident, body):
    current = _load(store, db, ident)
    if current.message != body["revision"] or current.token != body["review"]:
        raise messages.Conflict(STALE)
    return current


def save(store, db, review, state, **fields):
    from .collection_ledger import write

    write(
        store, db, KIND, key(review.ident), dict(state=state, owner=review.owner, nonce=uuid4().hex, **fields)
    )


def active_request(store, db, review, run):
    current = _load(store, db, review.ident)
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

    guard(store, web=True, db=db)
    if _load(store, db, review.ident).token != review.token:
        raise messages.Conflict(STALE)
    save(store, db, review, "pending", lease=store.lease_token, run_id=run)

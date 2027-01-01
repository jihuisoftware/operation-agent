"""Keep an author's reversible decision outside every publishable manuscript lookup."""
import json
import re
from dataclasses import dataclass

from . import asset_consent, business_run, content_release, creative_cards, portable_creative, publication_sources
from .creative_writing import card_of
from .operator_memory import identity
from .policy import now_iso, stored_policy
from .revision_lineage import require_current
from .session_authority import revision
from .store import encoded
from .writing_drafts import DraftConflict

HELD = "declined_content"
STALE = "稿件、账号或发布状态已变化，请刷新后重新核对"
PAGE = 20
VISIBLE = """kind='declined_content' AND (
    (json_extract(data,'$.editorial_hold.transferred') IS NOT 1 AND
     json_extract(data,'$.selected_topic.creative_brief.scope')=?)
    OR (json_extract(data,'$.editorial_hold.transferred')=1 AND
        json_extract(data,'$.editorial_hold.owner')=?))"""


@dataclass(frozen=True)
class Owner:
    scope: str
    portable: str
    stamp: str


def decision_owner(store, db):
    from .writing_preferences import binding

    if not store.workspace or getattr(store, "debug_id", None) or not business_run.active(store, db):
        raise DraftConflict(STALE)
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    parts = binding(store, db, policy, "xiaohongshu")
    business, topic, slot, account, site = parts
    if account:
        login = db.execute("SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?",
                           (slot, site)).fetchone()
        record = json.loads(login[0]) if login else {}
        if record.get("state") != "logged_in" or record.get("account_id") != account:
            raise DraftConflict(STALE)
    stamp = identity(str(store.workspace.root), parts, version, store.scope["run_epoch"],
                     revision(db, "binding", business), revision(db, "login", slot))
    portable = identity(business, topic, account, site)
    return Owner(identity(*parts), portable, stamp), policy


def _busy(db, key):
    release = content_release.load(db, key)
    if release and release["state"] != "cancelled":
        return True
    return bool(db.execute("""
        SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?
        UNION ALL SELECT 1 FROM objects WHERE kind='site_release' AND json_extract(data,'$.content_id')=?
          AND json_extract(data,'$.state') IS NOT 'cancelled' LIMIT 1
    """, (key, key)).fetchone())


def _offer(db, owner, key, post, action):
    release = content_release.load(db, key)
    return dict(action=action, revision=identity("creative-decision", owner.stamp, key, action,
                content_release.fingerprint(post), (release or {}).get("revision"), post.get("editorial_hold")))


def offer(store, db, post):
    card = card_of(post)
    if not card or post.get("debug_id") or post.get("kanban_target") or post.get("publication_state"):
        return None
    try:
        owner, policy = decision_owner(store, db)
    except DraftConflict:
        return None
    if _busy(db, post["id"]):
        return None
    if card["scope"] != owner.scope:
        try:
            proposal = portable_creative.offer(store, db, owner, policy, post)
        except ValueError as exc:
            post["creative_unavailable"] = str(exc)
            return None
        if proposal:
            post["creative_unavailable"] = "已核对原账号。请确认关联创作卡，再检查正文和配图。"
        return proposal
    return _offer(db, owner, post["id"], post, "decline")


def _can_read(owner, post):
    hold = post.get("editorial_hold") or {}
    if hold.get("transferred"):
        return hold.get("owner") == owner.portable
    return (card_of(post) or {}).get("scope") == owner.scope


def count(store, db):
    if not db.execute("SELECT 1 FROM objects WHERE kind='declined_content' LIMIT 1").fetchone():
        return 0
    try:
        owner, _ = decision_owner(store, db)
    except DraftConflict:
        return 0
    return db.execute("SELECT count(*) FROM objects WHERE " + VISIBLE, (owner.scope, owner.portable)).fetchone()[0]


def listing(store, page=1):
    if type(page) is not int or page < 1:
        raise ValueError("页码无效")
    with store.connection() as db:
        db.execute("BEGIN")
        owner, _ = decision_owner(store, db)
        result = []
        rows = db.execute("SELECT id,data FROM objects WHERE " + VISIBLE +
                          " ORDER BY json_extract(data,'$.editorial_hold.at') DESC, rowid DESC LIMIT ? OFFSET ?",
                          (owner.scope, owner.portable, PAGE + 1, (page - 1) * PAGE))
        for key, raw in rows:
            if len(result) == PAGE:
                return {"items": result, "more": True}
            post = json.loads(raw)
            result.append(dict(id=key, title=post["title"], work_name=post.get("work_name"),
                               excerpt=post["body"][:160], at=post["editorial_hold"]["at"],
                               decision_offer=_offer(db, owner, key, post, "restore")))
        return {"items": result, "more": False}


def _restore(store, db, owner, policy, value):
    hold = value.pop("editorial_hold", None)
    if hold and hold.get("transferred"):
        portable_creative.bind_card(value, card_of(value), owner)
    value.update(state="pending_review", manual=True, manual_revision=True,
                 quality={"pass": None, "reason": "已恢复，请重新核对正文和图片后人工审核"})
    try:
        publication_sources.snapshot(db, policy, value)
        if not value.get("asset_ids") or asset_consent.revisions(db, value, store) is None:
            raise ValueError(asset_consent.CHANGED)
        creative_cards.check_release(store, db, policy, value)
    except ValueError as exc:
        value.update(state="needs_material", quality={"pass": False, "reason": str(exc)})


def _change(store, db, owner, policy, key, body):
    from .draft_feedback import check_replacement

    action = body["action"]
    declining = action == "decline"
    source = HELD if action == "restore" else "content"
    target = HELD if declining else "content"
    row = db.execute("SELECT data FROM objects WHERE kind=? AND id=?", (source, key)).fetchone()
    if not row or _busy(db, key):
        raise DraftConflict(STALE)
    before = json.loads(row[0])
    post = dict(before)
    require_current(db, key)
    if not card_of(post) or post.get("debug_id") or post.get("kanban_target"):
        raise DraftConflict(STALE)
    if action == "rebind":
        post["id"] = key
        portable_creative.rebind(store, db, owner, policy, post, body["revision"])
    elif not _can_read(owner, post) or _offer(db, owner, key, post, action)["revision"] != body["revision"]:
        raise DraftConflict(STALE)
    stamp = now_iso()
    # Edit revisions also invalidate old clients' approvals, without inventing a text edit.
    post.update(edit_revision=post.get("edit_revision", 0) + 1, ready=False, review_pending=False,
                require_operator_release=True, updated=stamp)
    for field in ("automatic_review", "preview_last_part", "preview_previous_consent"):
        post.pop(field, None)
    if declining:
        post.update(editorial_hold={"at": stamp, "owner": owner.portable}, state="declined")
    else:
        _restore(store, db, owner, policy, post)
    check_replacement(db, key, before, post)
    db.execute("UPDATE objects SET kind=?,data=? WHERE id=? AND kind=?", (target, encoded(post), key, source))
    store.write_event(db, "creative_decision", dict(content_id=key, action=action, edit_revision=post["edit_revision"]))
    return dict(id=key, state=post["state"], action=action)


def change(store, key, body):
    if (set(body) != {"action", "revision", "request_id", "confirmed"} or body["confirmed"] is not True
            or body["action"] not in ("decline", "restore", "rebind") or not isinstance(body["request_id"], str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", body["request_id"])):
        raise ValueError("请在当前稿件中明确确认本次选择")
    receipt = "creative-decision:" + body["request_id"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        owner, policy = decision_owner(store, db)
        digest = identity(owner.scope, key, body)
        prior = db.execute("SELECT data FROM objects WHERE kind='creative_decision' AND id=?", (receipt,)).fetchone()
        if prior:
            previous = json.loads(prior[0])
            if previous["digest"] != digest:
                raise DraftConflict(STALE)
            return previous["result"]
        result = _change(store, db, owner, policy, key, body)
        db.execute("INSERT INTO objects VALUES (?, 'creative_decision', ?, ?)",
                   (receipt, encoded(dict(digest=digest, result=result)), now_iso()))
        return result

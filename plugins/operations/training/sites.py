"""Writing targets for user-added websites. Observed limits are advice only."""
import json
import re

from .. import login_status, manual_platforms, web_draft_checks, web_draft_lessons
from ..operator_targets import account_identity
from ..session_authority import revision
from ..web_automation import digest
from ..writing_drafts import DraftConflict

STALE = "网站、账号或登录检查已变化，请在运营画面重新核对账号后刷新"
PURPOSE = {"draft":"新建草稿", "article":"新建文章", "post":"新建帖子"}
DIRECT = {"/articles/new":"article", "/posts/new":"post"}


def _principal(db, slot, platform):
    row = db.execute("SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?",
                     (slot, platform)).fetchone()
    if not row:
        return None
    worker = json.loads(row[0]).get("worker")
    login = web_draft_checks.recent_login(db, slot, platform, worker) if worker else None
    if not login or not re.fullmatch(r"[\w.-]{1,100}", login["account_id"], re.ASCII):
        return None
    account = login["account_id"]
    return account if account_identity(db, slot, platform) == account else None


def available(store, db):
    sites = login_status.manual_sites(store, db)
    return {site: page["name"] for site, page in sites.items() if _principal(db, store.scope["account"], site)}


def target(store, db, platform):
    scope = store.scope
    if not store.workspace or platform not in login_status.manual_sites(store, db):
        raise DraftConflict(STALE)
    slot = scope["account"]
    account = _principal(db, slot, platform)
    if not account:
        raise DraftConflict(STALE)
    owner = (scope["id"], slot, platform, digest(account))
    row = db.execute("SELECT data FROM directory.web_draft_lessons WHERE " + web_draft_lessons.KEY, owner).fetchone()
    lesson = json.loads(row[0]) if row else {}
    rule = lesson.get("rule", {})
    verified = bool(rule and lesson.get("passes") == 2 and not lesson.get("blocked"))
    kind = rule.get("intent") or DIRECT.get(rule.get("path"), "draft")
    limits = lesson.get("limits") if verified else None
    view = {"origin": manual_platforms.learning_origin(db, platform, slot),
            "target": {"topic_id":scope["id"], "business_id":scope["business_id"],
                       "account":slot, "epoch":scope["run_epoch"]},
            "account_hint": "账号尾号 " + account[-4:], "verified": verified,
            "version": lesson.get("version", 0), "blocked": bool(lesson.get("blocked")),
            "passes": lesson.get("passes", 0), "limits": limits or {"title": -1, "body": -1},
            "purpose": PURPOSE[kind] if verified else "网站试写",
            "editor": ("纯文本编辑区" if rule.get("body") == "plaintext" else "多行文本框") if verified else ""}
    # Re-check the current login, but a healthy heartbeat must not break a generation.
    sequence = revision(db, "manual_login", slot + ":" + platform)
    binding = digest([owner, scope["run_epoch"], revision(db, "binding", scope["business_id"]),
                      view["origin"], sequence, lesson.get("revision")])
    return view, binding


def adapt(data, view):
    """Use only structural observations in model input, not account or website identifiers."""
    if "平台" in data:
        data["平台"] = "自定义网站"
    if "writing_skill" in data:
        data["writing_skill"]["platform"] = "自定义网站"
    guidance = {"用途": view["purpose"]}
    if view["verified"]:
        guidance["正文形式"] = view["editor"]
        for key, label in (("title","标题上限"), ("body","正文上限")):
            limit = view["limits"][key]
            if limit >= 0:
                guidance[label] = limit
    data["写作目标"] = guidance

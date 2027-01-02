"""A foreground article lesson scoped to one verified search and window."""
import hashlib
import json
import re
import time
import uuid

from . import article_navigation, article_sources, article_versions, phone_control, search_reading, search_lesson_quality as quality
from . import web_draft_checks
from .execution_pause import ExecutionPaused
from .policy import now_iso
from .search_lesson_access import client_attempt
from .search_lesson_versions import LOCALES, PUBLIC_COLLECTION, PUBLIC_SITE
from .session_authority import revision
from .web_control import block_reason
from .workspace_execution import claim_account, release_account

FIELDS = {
    **search_reading.FIELDS,
    **article_navigation.FIELDS,
    "article_begin": {"revision", "search", "mode", "path"},
    "article_propose": {"revision", "search", "path"},
    "article_recheck": {"revision", "search", "path", "layout", "candidate"},
    "article_observe": {"revision", "search", "path", "attempt"},
    "article_finish": {"revision", "search", "attempt", "layout", "digest"},
    "article_adopt": {"revision", "search", "path", "layout", "candidate"},
    "article_save": {"revision", "search", "path", "title", "text", "preview"},
    "article_receipt": {"revision", "search", "preview", "digest"},
    "article_compare": {"revision", "search", "path", "preview"},
    "article_byline_begin": {"revision", "search", "path", "preview"},
    "article_byline_finish": {"revision", "search", "path", "attempt", "layout", "digest", "author", "published"},
    "article_draft_begin": {"revision", "search", "path", "preview", "guard_version", "principal", "words"},
    "article_draft_finish": {"revision", "search", "path", "attempt", "layout", "digest", "author", "published",
                             "principal", "words"},
    "article_restore": {"revision"}, "article_forget": {"revision"},
    "article_history": {"revision"}, "article_revert": {"revision", "version"},
}
PATH = re.compile(r"/((?:(?:" + "|".join(map(re.escape, LOCALES)) + r")/)?"
                  + rf"(?:{PUBLIC_SITE}/)?(?:article|post|item|note|story|p|{PUBLIC_COLLECTION}))/"
                  + r"([a-zA-Z0-9_-]{1,80})/?")
CONTROL_NAMES = frozenset("search|find|results|new|create|edit|delete|publish|submit|reply|login|logout|register|pay|checkout|settings|messages".split("|"))
STALE = "结果、页面或许可已变化，请重新搜索后再确认"
LAYOUT_PROTOCOLS = {
    "article": 1, "main": 1, "article-body": 2,
    "article-header": 3, "article-title-body": 3,
    "main-header": 3, "main-title-body": 3, "main-header-body": 3,
}
LAYOUTS = tuple(LAYOUT_PROTOCOLS)


def _hash(lesson, value):
    return hashlib.sha256((lesson["salt"] + value).encode()).hexdigest()


def scope_stamp(store, db, session):
    business = store.scope["business_id"]
    account = store.scope["account"]
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    return [session, version, revision(db, "binding", business), revision(db, "login", account),
            phone_control.revision(store, db)]


def bind_search(store, db, lesson):
    pending = lesson["pending"]
    if pending.get("mode") == "search":
        pending["scope"] = scope_stamp(store, db, pending["session"])


def remember(store, db, lesson, pending, ids):
    if ids and pending.get("scope") == scope_stamp(store, db, pending["session"]):
        lesson["recent"] = {"scope": pending["scope"], "expires": time.time() + 300, "observed": now_iso(),
                            "token": _hash(lesson, pending["id"]), "items": [_hash(lesson, key) for key in ids]}
        search_reading.supersede(lesson, lesson["recent"])


def view(lesson):
    if not lesson.get("rule") or lesson.get("passes") != 2:
        return {}
    article = lesson.get("article", {})
    # Earlier renderers must not mistake an unsupported combination for drift.
    protocol = LAYOUT_PROTOCOLS.get(article["rule"]["layout"], 0) if article.get("rule") else 1
    return {"article": {"protocol": protocol, "layouts": LAYOUTS, "wait_for_body": True,
                        "supports_history": True, "supports_open": True, "supports_save_receipt": True,
                        "supports_layout_recheck": True,
                        **{key: article[key] for key in (
        "rule", "version", "passes", "blocked", "previous", "restored_from", "verified_at") if key in article}}}


def _target(lesson, recent, path):
    match = PATH.fullmatch(path) if isinstance(path, str) else None
    if not match:
        raise ValueError(STALE)
    route, item = match.groups()
    if item.lower() in CONTROL_NAMES:
        raise ValueError(STALE)
    # Keep the exact language and collection in the key, even for identical slugs.
    digest = _hash(lesson, route.replace("/", "-") + "_" + item)
    if digest not in recent["items"]:
        raise ValueError("仅可选择最近一次搜索返回的公开结果")
    return route, digest


def _begin(store, db, lesson, body, window, recent, preview=None, *, proposal=None):
    from .recycle_materials import blocked
    from .manual_platforms import learning_origin

    route, item = _target(lesson, recent, body["path"])
    article = lesson.get("article", {})
    mode = "read" if preview else body["mode"]
    if mode != "teach":
        if (article.get("blocked") or article.get("rule", {}).get("route") != route
                or mode != ("read" if article.get("passes") == 2 else "trial")):
            raise ValueError("请核对正文路径并按顺序完成示范和试跑")
        if mode == "trial" and item in article.get("examples", []):
            raise ValueError("请选择不同于示范和之前试跑的另一篇文章")
    origin = learning_origin(db, body["site"], body["account"])
    url = origin + body["path"]
    if blocked(db, url):
        raise ValueError("该链接已设置为不再采集")
    expires = min(time.time() + 5, recent["expires"])
    if previous := preview or proposal:
        expires = min(expires, previous["expires"])
    attempt = claim_step(store, db, lesson, body, recent, expires)
    lesson["pending"] = {"id": attempt, "window": window, "session": body["session"], "detail": mode,
                         "route": route, "item": item, "path_hash": _hash(lesson, body["path"]), "next": "article"}
    permit = {"attempt": attempt, "expires": expires, "mode": mode}
    if body["action"] == "article_draft_begin":
        web_draft_checks.bind(store, db, body, origin, lesson["pending"], preview)
    elif mode == "read":
        _bind_trial(db, url, lesson["pending"], permit, preview)
    if body.get("guard_version") == 1:
        ticket = "article-" + uuid.uuid4().hex
        lesson["pending"].update(next="article_observe", expires=expires, client_attempt=ticket)
        permit.update(phase="ready", attempt=ticket)
        permit.pop("challenge", None)
    return permit, False


def _layout_step(store, db, lesson, body, window, recent):
    proposal = None
    if body["action"] == "article_recheck":
        proposal = _decision(lesson, recent, body, "proposal")
        if proposal["layout"] != body["layout"]:
            raise ValueError(STALE)
    permit, _ = _begin(store, db, lesson, dict(body, mode="teach", guard_version=1),
                       window, recent, proposal=proposal)
    # An older reader must not finish an in-flight check as an ordinary demonstration.
    lesson["pending"].update(next="layout_observe", expected_layout=proposal["layout"] if proposal else "")
    return permit, False


def claim_step(store, db, lesson, body, recent, expires):
    attempt = "article-" + uuid.uuid4().hex
    try:
        ok = claim_account(store, db, {"id": attempt, "kind": "search_lesson", "expires": expires}, body["worker"])
    except ExecutionPaused as exc:
        raise ValueError(STALE) from exc
    if not ok:
        raise ValueError("该账号正在执行其他任务，请稍后再试")
    quality.complete(lesson, "unknown")
    recent.pop("decision", None)
    return attempt


def _bind_trial(db, url, pending, permit, preview):
    from .trial_web_check import binding

    trial = binding(db, url)
    if trial:
        pending["trial"] = trial
    if preview:
        if not trial or trial != preview.get("trial"):
            raise ValueError(STALE)
        challenge = uuid.uuid4().hex
        pending.update(detail="byline", digest=preview["digest"], challenge=challenge)
        permit["challenge"] = challenge


def _pending(store, db, lesson, body, window, step):
    pending = lesson.get("pending", {})
    if "expected_layout" in pending:
        step = "layout_observe" if step == "article_observe" else "layout_finish"
    if (not pending.get("detail") or pending.get("next") != step or client_attempt(pending) != body["attempt"]
            or pending["window"] != window or pending["session"] != body["session"]
            or not quality.owns(quality.live_lease(store, db), store.scope["id"], pending)):
        raise ValueError(STALE)
    return pending


def _observe(store, db, lesson, body, window, recent, origin):
    from .recycle_materials import blocked
    from .trial_web_check import binding

    pending = _pending(store, db, lesson, body, window, "article_observe")
    _target(lesson, recent, body["path"])
    url = origin + body["path"]
    mode = pending["detail"]
    if (pending["path_hash"] != _hash(lesson, body["path"]) or pending["expires"] <= time.time()
            or blocked(db, url) or mode in ("read", "byline") and binding(db, url) != pending.get("trial")):
        raise ValueError(STALE)
    pending["next"] = "layout_finish" if "expected_layout" in pending else "article"
    grant = dict(attempt=client_attempt(pending), mode=mode, phase="observe", expires=pending["expires"])
    if mode == "draft":
        _, _, grant["draft_principal"] = web_draft_checks.validate(store, db, body, origin, pending)
    if mode in ("byline", "draft"):
        grant.update(mode="read", challenge=pending["challenge"])
    return grant, False


def _consume(store, db, lesson, body, window, recent):
    pending = _pending(store, db, lesson, body, window, "article")
    mode, layout = pending["detail"], body["layout"]
    finishes = {"byline": "article_byline_finish", "draft": "article_draft_finish"}
    if body["action"] != finishes.get(mode, "article_finish"):
        raise ValueError(STALE)
    if mode in finishes:
        _target(lesson, recent, body["path"])
        if pending["path_hash"] != _hash(lesson, body["path"]):
            raise ValueError(STALE)
    if layout not in (*LAYOUTS, "changed") or (mode in ("teach", "trial") and body["digest"] != ""):
        raise ValueError("无法识别文章布局")
    release_account(store, db, pending["id"], body["worker"])
    return lesson.pop("pending")


def _finish(store, db, lesson, body, window, recent, origin):
    pending = _consume(store, db, lesson, body, window, recent)
    mode, layout = pending["detail"], body["layout"]
    article = lesson.get("article", {})
    if mode == "draft" and layout != article["rule"]["layout"]:
        web_draft_checks.validate(store, db, body, origin, pending)
    if mode != "teach" and layout != article["rule"]["layout"]:
        article["blocked"] = True
        return {}, True
    if mode == "draft":
        return {"draft_check": web_draft_checks.compare(store, db, body, origin, pending)}, False
    if mode == "byline":
        from .trial_web_check import compare
        if pending["digest"] != body["digest"]:
            raise ValueError("正文已变化，请重新预览")
        pending["observed"] = now_iso()
        return {"web_check": compare(store, db, origin + body["path"], pending, byline=body)}, False
    if mode == "trial":
        article["passes"] += 1
        article["examples"].append(pending["item"])
        if article["passes"] == 2:
            del article["examples"]
            article["verified_at"] = now_iso()
        return {}, True
    if pending.get("expected_layout") and layout != pending["expected_layout"]:
        return {"layout_changed": True}, False
    if layout == "changed":
        raise ValueError("未识别到唯一的公开正文")
    token = uuid.uuid4().hex
    decision = {"expires": time.time() + 90, "path_hash": pending["path_hash"], "mode": mode,
                "layout": layout, "token": _hash(lesson, token)}
    if "expected_layout" in pending:
        if pending["expected_layout"]:
            decision["mode"] = "checked"
            decision["expires"] = pending["expires"]
        else:
            decision["mode"] = "proposal"
    if mode == "read":
        if not isinstance(body["digest"], str) or not re.fullmatch("[a-f0-9]{64}", body["digest"]):
            raise ValueError("正文预览摘要无效")
        decision["digest"] = body["digest"]
        decision["observed"] = now_iso()
    recent["decision"] = decision
    return _options(store, db, body, origin, recent, pending, token), False


def _options(store, db, body, origin, recent, pending, token):
    decision = recent["decision"]
    if decision["mode"] != "read":
        return {"candidate": token}
    result = {"preview": token}
    if "origin_token" in recent:
        return result
    if pending.get("trial"):
        decision["trial"] = pending["trial"]
        result.update(trial_available=True, byline_available=True)
    if web_draft_checks.offer(store, db, body, origin, decision):
        result["draft_available"] = True
    return result


def _replace(lesson, rule, examples):
    previous = lesson.get("article", {})
    current = {"rule": rule, "passes": 0, "examples": examples, "version": previous.get("version", 0) + 1}
    if previous.get("passes") == 2:
        current["previous"] = previous["rule"]
    elif previous.get("previous") != rule and previous.get("previous"):
        current["previous"] = previous["previous"]
    lesson["article"] = current


def _decision(lesson, recent, body, *modes):
    token = body["preview" if "read" in modes else "candidate"]
    decision = recent.pop("decision", {})
    if (decision.get("mode") not in modes or decision["expires"] <= time.time()
            or decision["path_hash"] != _hash(lesson, body["path"]) or not isinstance(token, str)
            or _hash(lesson, token) != decision["token"]):
        raise ValueError(STALE)
    return decision


def _confirm(store, db, lesson, body, origin, recent, window):
    from .recycle_materials import blocked

    route, item = _target(lesson, recent, body["path"])
    if blocked(db, origin + body["path"]):
        raise ValueError("该链接已设置为不再采集")
    modes = ("teach", "checked") if body["action"] == "article_adopt" else ("read",)
    decision = _decision(lesson, recent, body, *modes)
    if body["action"] in ("article_byline_begin", "article_draft_begin"):
        return _begin(store, db, lesson, body, window, recent, decision)
    if body["action"] == "article_compare":
        from .trial_web_check import compare
        return {"web_check": compare(store, db, origin + body["path"], decision)}, False
    if body["action"] == "article_save":
        from .execution.observations import Observation, attach
        from .phone_articles import link

        if decision["digest"] != article_sources.fingerprint(body):
            raise ValueError("预览内容变化，请重新读取")
        url = origin + body["path"]
        identity = article_sources.save(store, db, url, body, lesson["article"]["version"])
        link(store, db, body["site"], body["revision"], url, identity)
        # Only confirmed previews contribute evidence. The scoped session also
        # binds the originating search to this same endpoint generation.
        attach(db, identity, url,
               Observation("search-" + recent.get("origin_token", recent["token"]), window["id"], "search", (url,), recent["observed"]),
               Observation("read-" + decision["token"], window["id"], "read", (url,), decision["observed"]))
        # Replace the one-use decision with a read-only receipt. Starting
        # another observation clears this slot, including on older desktops.
        recent["decision"] = dict(mode="saved", source=identity, token=decision["token"], expires=decision["expires"])
        return {"source_id": identity}, False
    if decision["layout"] != body["layout"]:
        raise ValueError(STALE)
    _replace(lesson, {"route": route, "layout": body["layout"]}, [item])
    return {}, True


def _manage(store, db, lesson, body):
    from .search_lesson_versions import require_idle
    key = (store.scope["id"], body["account"], body["site"])
    pending = lesson.get("pending", {})
    if body["action"] == "article_forget" and pending.get("detail"):
        db.execute("""DELETE FROM directory.account_leases
                      WHERE topic_id=? AND account_id=? AND command_id=?""", (*key[:2], pending["id"]))
        del lesson["pending"]
    else:
        require_idle(db, key, lesson)
    lesson.pop("recent", None)
    if body["action"] == "article_forget":
        lesson.pop("article", None)
        return
    if body["action"] == "article_revert":
        rule = article_versions.prior(db, key, body["version"])
        _replace(lesson, rule, [])
        lesson["article"]["restored_from"] = body["version"]
        return
    old = lesson.get("article", {}).get("previous")
    if not old:
        raise ValueError("没有可恢复的正文版本")
    _replace(lesson, old, [])


def handle(store, db, lesson, body, window, session, origin):
    action = body["action"]
    if (not lesson.get("rule") or lesson.get("passes") != 2 or lesson.get("blocked")
            or session != body["session"] or block_reason(db)):
        raise ValueError(STALE)
    if action == "article_history":
        key = (store.scope["id"], body["account"], body["site"])
        return {"article_history": article_versions.history(db, key)}, False
    if action in search_reading.FIELDS:
        return search_reading.handle(store, db, lesson, body, window, origin), False
    if action in ("article_restore", "article_forget", "article_revert"):
        _manage(store, db, lesson, body)
        return {}, True
    recent = search_reading.context(store, db, lesson, body)
    if (not recent or not recent.get("observed") or recent["expires"] <= time.time() or not isinstance(body["search"], str)
            or recent["token"] != _hash(lesson, body["search"]) or scope_stamp(store, db, session) != recent["scope"]):
        raise ValueError(STALE)
    if action == "article_begin":
        return _begin(store, db, lesson, body, window, recent)
    if action in ("article_propose", "article_recheck"):
        return _layout_step(store, db, lesson, body, window, recent)
    if action == "article_receipt":
        decision = recent.get("decision", {})
        if (decision.get("mode") != "saved" or decision["expires"] <= time.time()
                or not isinstance(body["preview"], str) or _hash(lesson, body["preview"]) != decision["token"]):
            raise ValueError(STALE)
        return article_sources.receipt(db, origin, decision, window["id"], body["digest"]), False
    if action in article_navigation.FIELDS:
        return article_navigation.handle(store, db, lesson, body, window, recent, origin), False
    if action == "article_observe":
        return _observe(store, db, lesson, body, window, recent, origin)
    if action in ("article_finish", "article_byline_finish", "article_draft_finish"):
        return _finish(store, db, lesson, body, window, recent, origin)
    return _confirm(store, db, lesson, body, origin, recent, window)

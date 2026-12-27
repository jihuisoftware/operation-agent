"""One user-requested comparison on a held public page. No search, navigation or import."""

import json
import re
import time
from uuid import uuid4

from . import article_lessons, web_draft_checks, web_lessons
from .lesson_privacy import sensitive
from .manual_platforms import learning_origin
from .recycle_materials import blocked
from .trial_byline import INSTANT, _author
from .web_automation import digest

ACTIONS = {
    "public_inspect": set(),
    "public_read": {"review"},
    "public_finish": {"ticket", "words", "author", "published"},
}
BASE = (web_lessons.FIELDS - {"rule"}) | {"path", "layout"}
STALE = "本次核对已失效，请重新识别公开作品页"
RULE = "请先在本站完成搜索和正文教学，确认当前路径与版式通过验证且未停用"
UNSAFE = re.compile(
    r"auth|captcha|cookie|inbox|login|message|password|private|profile|secret|session|token|verify|wallet|otp",
    re.IGNORECASE,
)


def _validate(body):
    if set(body) != BASE | ACTIONS[body["action"]] or not web_lessons.valid_binding(body):
        raise ValueError(STALE)
    path = body["path"]
    match = article_lessons.PATH.fullmatch(path) if isinstance(path, str) else None
    if not match or body["layout"] not in article_lessons.LAYOUTS:
        raise ValueError(RULE)
    route, item = match.groups()
    if item.lower() in article_lessons.CONTROL_NAMES or UNSAFE.search(item) or sensitive(item, keyword=True):
        raise ValueError("仅可核对无敏感标识的公开作品")
    return route


def _reader(db, key, route, layout):
    row = db.execute(
        """SELECT revision,data FROM directory.search_lessons
                         WHERE topic=? AND account=? AND site=?""",
        key[:3],
    ).fetchone()
    lesson = json.loads(row["data"]) if row else {}
    article = lesson.get("article", {})
    if (
        not lesson.get("rule")
        or lesson.get("paused")
        or lesson.get("blocked")
        or lesson.get("passes") != 2
        or not web_lessons.matches(article, {"route": route, "layout": layout})
    ):
        raise ValueError(RULE)
    return [row["revision"], lesson["salt"], article["version"]]


def _scope(store, db, body, route):
    key, account, policy, stamp = web_lessons.scope_for(store, db, body, "fields")
    topic, slot, site, principal = key
    origin = learning_origin(db, site, slot)
    if (
        not policy["enabled"]
        or policy["paused"]
        or not policy["modules"]["research"]
        or blocked(db, origin + body["path"])
    ):
        raise ValueError("当前主题未启用采集、已暂停或此地址已禁止采集")
    reader = _reader(db, key, route, body["layout"])
    owner = web_draft_checks.owner_key(topic, (origin, principal))
    if not db.execute("SELECT 1 FROM directory.web_draft_origins WHERE owner=?", (owner,)).fetchone():
        raise ValueError(web_draft_checks.UNKNOWN)
    binding = {k: body[k] for k in BASE - {"action"}}
    return owner, account, digest([stamp, reader, binding])


def _issue(db, slot, stamp, field, now, expiry):
    nonce = uuid4().hex
    db.execute("DELETE FROM directory.web_draft_previews WHERE expires<=?", (now,))
    db.execute(
        "INSERT OR REPLACE INTO directory.web_draft_previews VALUES (?,?,?)",
        (slot, digest([stamp, field, nonce]), expiry),
    )
    return {field: nonce, "expires": expiry}


def _consume(db, slot, stamp, field, body, now):
    token = body[field]
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError(STALE)
    row = db.execute(
        """DELETE FROM directory.web_draft_previews
                         WHERE owner=? AND approval=? AND expires>? RETURNING expires""",
        (slot, digest([stamp, field, token]), now),
    ).fetchone()
    if not row:
        raise ValueError(STALE)
    return row[0]


def _challenge(ticket):
    # Only the independent byline challenge is exposed to the guest document.
    return digest(["public-author", ticket])[:32]


def _finish(db, topic, body, owner, account):
    challenge, date = _challenge(body["ticket"]), body["published"]
    if not web_lessons.fingerprint(body["words"]) or _author(account, challenge, body["author"]) != "same":
        raise ValueError("无法核实当前账号的公开署名，未记录核对结果")
    if not isinstance(date, str) or not INSTANT.fullmatch(date):
        raise ValueError("未能核实公开发布时间")
    effect = web_draft_checks.find_effect(db, owner, body["path"], body["words"])
    return web_draft_checks.record(db, topic, body, owner, account, challenge, effect)


def handle(store, body):
    route = _validate(body)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        owner, account, stamp = _scope(store, db, body, route)
        # Independent of form previews. A newer inspection supersedes the old
        # decision even if an earlier window is still waiting for a response.
        slot = digest(["public-check", owner])
        now = time.time()
        if body["action"] == "public_inspect":
            return _issue(db, slot, stamp, "review", now, now + 90)
        if body["action"] == "public_read":
            expires = _consume(db, slot, stamp, "review", body, now)
            grant = _issue(db, slot, stamp, "ticket", now, min(now + 5, expires))
            return {**grant, "challenge": _challenge(grant["ticket"])}
        _consume(db, slot, stamp, "ticket", body, now)
        # A negative comparison spends the same single read as a match.
        try:
            return _finish(db, store.scope["id"], body, owner, account)
        except ValueError as exc:
            error = exc
    raise error

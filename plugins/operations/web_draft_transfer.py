"""Explicit one-off text handoff to a manually held editor. No publish command or retry."""
import json
import time
from datetime import UTC, datetime
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_draft_previews(
    owner TEXT PRIMARY KEY, approval TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS web_draft_transfers(
    effect TEXT PRIMARY KEY, document TEXT UNIQUE NOT NULL, attempt TEXT UNIQUE NOT NULL,
    review TEXT NOT NULL, started REAL NOT NULL, outcome TEXT NOT NULL, topic TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS web_draft_owner ON web_draft_transfers(topic);
CREATE TABLE IF NOT EXISTS web_draft_choices(
    effect TEXT PRIMARY KEY REFERENCES web_draft_transfers(effect) ON DELETE CASCADE,
    choice TEXT NOT NULL UNIQUE);
"""
EXTRA = {
    "preview": {"option", "limits"},
    "fill": {"option", "limits", "ticket", "accept_autosave"},
    "record": {"attempt"},
}
CHANGED = "稿件、输入框或确认信息已变化，请重新核对"
REPLAY = "此页或同一账号的相同稿件已有填写记录，请到网站核对，不会重复填写"
TRANSFER_SECONDS = 5


def portable_holds(directory, topic):
    # A read-back proves the field contents, never the site's save status. Carry
    # only a non-executable duplicate guard, including attempts with no reply.
    for effect, started in directory.execute(
            "SELECT effect,started FROM web_draft_transfers WHERE topic=?", (topic,)):
        yield dict(id=uuid4().hex, operation="draft_fill", state="held", effect=effect,
                   day=datetime.fromtimestamp(started, UTC).date().isoformat(), reference=effect[:16],
                   title="", reviewed="")


def portable_guard(business, topic, effects):
    keys = sorted(row["effect"] for row in effects if row["operation"] == "draft_fill")
    return {"draft_fill_guard": _digest([business, topic, keys])} if keys else {}


def _previous(db, effect):
    row = db.execute("SELECT outcome FROM directory.web_draft_transfers WHERE effect=?", (effect,)).fetchone()
    if row:
        return row[0]
    if db.execute("""SELECT 1 FROM directory.transfer_effects
            WHERE operation='draft_fill' AND state='held' AND effect=? LIMIT 1""", (effect,)).fetchone():
        return "uncertain"
    return None


def _digest(value):
    from .web_automation import digest
    return digest(value)


def projection(db, target, draft, option):
    from .lesson_privacy import sensitive

    title, text = draft.get("title"), draft.get("body")
    if (draft.get("debug_id") or draft.get("visibility", "public") != "public"
            or not isinstance(title, str) or not title.strip() or not title.isprintable() or len(title) > 200
            or not isinstance(text, str) or not text.strip() or len(text) > 24576):
        return None
    # A native textarea normalizes CRLF and CR to LF. HTML maxlength counts UTF-16 units.
    normalized = text.replace("\r\n", "\n")
    if sensitive(title + "\n" + normalized):
        return None
    display = {"title": title, "title_units": len(title.encode("utf-16-le")) // 2,
               "body_units": len(normalized.encode("utf-16-le")) // 2}
    effect = _digest([target, title, normalized])
    previous = _previous(db, effect)
    if previous:
        display["transfer"] = previous
    elif isinstance(draft.get("source_ids"), list):
        display["option"] = option
    return display, draft, normalized, effect


def training_options(store, db, body, policy, target):
    if body.get("include_training") is not True:
        return ()
    from .training.web_candidates import candidates
    return candidates(store, db, body["site"], body["version"], policy, target)


def _drafts(db, target, trained):
    from .content_library import JOIN, FILTERS

    yield from trained
    rows = db.execute("SELECT c.id,c.data,r.data " + JOIN + " AND " + FILTERS["drafts"] + " ORDER BY c.rowid DESC LIMIT 10")
    for row in rows:
        draft = json.loads(row[1])
        item = projection(db, target, draft, _digest([row[0], draft, row[2]]))
        if item:
            yield item


def public_check(db, topic, effect):
    row = db.execute("""SELECT c.state,c.observed FROM directory.web_draft_checks c
        JOIN directory.web_draft_transfers t ON t.effect=c.effect
        WHERE t.topic=? AND c.effect=?""", (topic, effect)).fetchone()
    return {"state": row[0], "observed_at": row[1]} if row else None


def summary(db, topic, item):
    display, _, _, effect = item
    if topic and display.get("transfer"):
        if check := public_check(db, topic, effect):
            display["public_check"] = check
    return display


def summaries(db, target, *, topic=None, trained=()):
    return [summary(db, topic, item) for item in _drafts(db, target, trained)]


def _sources(db, policy, draft):
    from .publication_sources import snapshot
    from .writing_origin import original

    if not draft["source_ids"] and not original(draft):
        raise ValueError("请先核对稿件来源或声明本人原创")
    return snapshot(db, policy, draft)


def check_limits(rule, limits):
    if (not isinstance(limits, dict) or set(limits) != {"title", "body"}
            or (rule["body"] == "plaintext" and limits["body"] != -1)
            or any(type(v) is not int or not -1 <= v <= 2147483647 for v in limits.values())):
        raise ValueError(CHANGED)


def _selection(db, target, body, trained):
    from . import web_draft_lookup

    limits = body["limits"]
    check_limits(body["rule"], limits)
    if isinstance(body["option"], str) and body["option"].startswith(web_draft_lookup.PREFIX):
        choices = web_draft_lookup.selected(db, target, body)
    else:
        choices = _drafts(db, target, trained)
    for display, draft, text, effect in choices:
        if "option" not in display or body["option"] != display["option"]:
            continue
        if any(0 <= limit < display[k + "_units"] for k, limit in limits.items()):
            raise ValueError("稿件超出输入框上限，请修改原稿后重新核对")
        return draft, text, effect, display.get("training_version")
    raise ValueError("未找到可填写的原稿，可能已变更、排期或填写过，请先核对")


def _record(db, body):
    # A delayed first response cannot confirm a page beyond the grant. A lost
    # response for an already recorded attempt can still be acknowledged.
    now = time.time()
    updated = db.execute("""UPDATE directory.web_draft_transfers SET outcome='filled'
        WHERE attempt=? AND review=? AND document=?
          AND (outcome='filled' OR (outcome='uncertain' AND started<=? AND ? < min(started+?,?)))""",
        (body["attempt"], body["review"], body["sample"], now, now, TRANSFER_SECONDS, body["issued"] + 90))
    if not updated.rowcount:
        raise ValueError(CHANGED)
    return {"transfer": "filled"}


def _consume(store, db, body, owner, approval, effect, target, now):
    from .execution import writes
    if body["accept_autosave"] is not True or not db.execute(
            "DELETE FROM directory.web_draft_previews WHERE owner=? AND approval=? AND expires>?",
            (owner, _digest([approval, body["ticket"]]), now)).rowcount:
        raise ValueError(CHANGED)
    attempt = uuid4().hex
    expires = min(now + TRANSFER_SECONDS, body["issued"] + 90)
    if expires <= now:
        raise ValueError(CHANGED)
    # Cross-topic and across site removal/re-addition. Losing the response never frees the claim.
    if not db.execute("""INSERT OR IGNORE INTO directory.web_draft_transfers
            VALUES (?,?,?,?,?,'uncertain',?)""",
            (effect, body["sample"], attempt, body["review"], now, store.scope["id"])).rowcount:
        raise ValueError(REPLAY)
    writes.reserve(store, db, body["worker"], {"id": attempt, "expires": expires}, *target)
    return {"attempt": attempt, "expires": expires}


def handle(store, db, body, target, account, policy):
    from .readiness import browser_work_pending
    if body["action"] == "record":
        return _record(db, body)
    if policy["paused"] or not policy["enabled"] or not policy["modules"]["content"] or browser_work_pending(store, db):
        raise ValueError("请先启用当前计划和写稿模块，并等待其他网页任务结束")
    trained = training_options(store, db, body, policy, target)
    draft, text, effect, training_version = _selection(db, target, body, trained)
    sources = _sources(db, policy, draft)
    owner = _digest([store.scope["id"], store.scope["account"], body["site"], body["worker"]])
    approval = _digest([body["review"], target, body["option"], body["limits"], effect, sources])
    now = time.time()
    if body["action"] == "preview":
        if db.execute("SELECT 1 FROM directory.web_draft_transfers WHERE document=?", (body["sample"],)).fetchone():
            raise ValueError(REPLAY)
        ticket = uuid4().hex
        db.execute("DELETE FROM directory.web_draft_previews WHERE expires<=?", (now,))
        db.execute("INSERT OR REPLACE INTO directory.web_draft_previews VALUES (?,?,?)",
                   (owner, _digest([approval, ticket]), body["issued"] + 90))
        return {"origin": target[0], "account": account, "title": draft["title"], "body": text, "ticket": ticket}
    from .web_draft_checks import remember
    grant = _consume(store, db, body, owner, approval, effect, target, now)
    if training_version is not None:
        db.execute("INSERT INTO directory.web_draft_choices VALUES (?,?)", (effect, body["option"]))
    remember(db, store.scope["id"], target, effect, draft["title"], text)
    return grant

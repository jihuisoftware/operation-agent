"""Operator-saved, exact comment answers. These never enter the automated FAQ or model input."""

from datetime import date
import json
import re
import time
from uuid import uuid4

from .policy import local_day, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS site_answers(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    slot TEXT NOT NULL, site TEXT NOT NULL, principal TEXT NOT NULL, question TEXT NOT NULL,
    revision TEXT NOT NULL UNIQUE, source TEXT, answer TEXT, saved TEXT, valid_until TEXT,
    PRIMARY KEY(topic,slot,site,principal,question));
CREATE INDEX IF NOT EXISTS site_answers_book ON site_answers(topic,slot,site,principal,saved DESC)
    WHERE answer IS NOT NULL;
CREATE TABLE IF NOT EXISTS site_answer_uses(
    revision TEXT NOT NULL, receipt TEXT NOT NULL, edited INTEGER NOT NULL,
    PRIMARY KEY(revision,receipt));
CREATE TRIGGER IF NOT EXISTS retire_answer_usage AFTER UPDATE OF revision ON site_answers
WHEN NEW.revision!=OLD.revision BEGIN
    DELETE FROM site_answer_uses WHERE revision=OLD.revision;
END;
CREATE TRIGGER IF NOT EXISTS erase_answer_usage AFTER DELETE ON site_answers BEGIN
    DELETE FROM site_answer_uses WHERE revision=OLD.revision;
END;
CREATE TRIGGER IF NOT EXISTS forget_topic_answers AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM site_answers WHERE topic=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS forget_removed_site_answers AFTER INSERT ON preferences
WHEN NEW.id GLOB 'manual-platforms:*' AND json_type(NEW.data)='array' BEGIN
    DELETE FROM site_answers WHERE 'manual-platforms:'||slot=NEW.id AND NOT EXISTS(
        SELECT 1 FROM json_each(NEW.data) AS page WHERE json_extract(page.value,'$.id')=site_answers.site
    );
END;
"""
OPERATIONS = {
    "site_author": {"text", "confirmed"},
    "site_remember": {"answer_review", "valid_until", "confirmed"},
    "site_reuse": {"answer_review", "text", "confirmed"},
}
SCOPE = "topic=? AND slot=? AND site=? AND principal=?"
STALE = "本站答复已变化、撤回或过期，请重新查看"


def account(store, db, site):
    from . import messages, web_control
    from .business_run import active
    from .manual_platforms import learning_origin, selected_topic
    from .session_authority import revision
    from .web_automation import digest

    if not store.workspace or not isinstance(site, str) or not re.fullmatch("manual-[a-f0-9]{32}", site):
        raise ValueError("请选择自定义网站")
    scope = store.scope
    slot = scope["account"]
    if not active(store, db) or not selected_topic(store, db) or web_control.scope_account(store, db) != slot:
        raise ValueError("当前业务、主题或账号已变化，请刷新")
    learning_origin(db, site, slot)
    row = db.execute(
        "SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?", (slot, site)
    ).fetchone()
    login = json.loads(row[0]) if row else {}
    actor = login.get("account_id", "")
    if (
        login.get("state") != "logged_in"
        or not actor
        or actor.startswith("web-")
        or not 0 <= time.time() - login.get("checked", 0) < 900
    ):
        raise messages.Conflict("请先在运营平台检查本站登录，并确认与原收件账号一致")
    book = (scope["id"], slot, site, digest(actor))
    stamp = [
        scope["run_epoch"],
        revision(db, "binding", scope["business_id"]),
        revision(db, "manual_login", slot + ":" + site),
        revision(db, "topic_review", scope["id"]),
    ]
    return book, actor, stamp


def question(text):
    from .web_automation import digest

    return digest(["site-answer", text])


def _entry(db, current):
    from .web_automation import digest

    key = (*current.book, question(current.text))
    row = db.execute(f"SELECT * FROM directory.site_answers WHERE {SCOPE} AND question=?", key).fetchone()
    # Keep the last revision in the comparison after withdrawal to prevent a
    # stale, once-empty window from restoring a subsequently removed answer.
    token = digest(["site-answer", current.token, row["revision"] if row else None])
    return key, row, token


def expired(row, day):
    return bool(row["valid_until"] and row["valid_until"] < day)


def offer(db, current):
    _, entry, token = _entry(db, current)
    day = local_day(current.policy)
    info = {"review": token, "day": day}
    if entry and entry["answer"]:
        info.update(valid_until=entry["valid_until"], saved=entry["saved"], expired=expired(entry, day))
        if not info["expired"] or current.state == "reviewed":
            info["text"] = entry["answer"]
    return info


def _remember(db, current, body, key, entry):
    from .site_reply import safe_text

    if current.state != "reviewed":
        raise ValueError("请先复核并保存本条回复")
    text = safe_text(current.draft["text"], 500)
    until = body["valid_until"]
    if not isinstance(until, str) or (
        until and (date.fromisoformat(until).isoformat() != until or until < local_day(current.policy))
    ):
        raise ValueError("有效期不能早于本主题今天")
    if entry and (entry["answer"], entry["valid_until"]) == (text, until):
        return
    db.execute(
        """INSERT INTO directory.site_answers
        (topic,slot,site,principal,question,revision,source,answer,saved,valid_until)
        VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(topic,slot,site,principal,question) DO UPDATE SET
        revision=excluded.revision,source=excluded.source,answer=excluded.answer,
        saved=excluded.saved,valid_until=excluded.valid_until""",
        (*key, uuid4().hex, current.ident, text, now_iso(), until),
    )


def apply(store, db, current, body):
    from . import messages, site_reply

    if body["confirmed"] is not True:
        raise ValueError("请核对评论、答复和使用范围")
    action = body["operation"]
    key, entry, token = _entry(db, current)
    if action != "site_author" and token != body["answer_review"]:
        raise messages.Conflict(STALE)
    if action == "site_remember":
        _remember(db, current, body, key, entry)
        return {"ok": True}
    if current.state not in ("available", "question"):
        raise messages.Conflict(site_reply.STALE)
    text = site_reply.safe_text(body["text"], 500)
    if action == "site_reuse":
        if not entry or not entry["answer"] or expired(entry, local_day(current.policy)):
            raise messages.Conflict(STALE)
        # Discarding and picking again is not a new comment. Count the first
        # approved use of this version, never a preview, click or a copy.
        db.execute(
            """INSERT INTO directory.site_answer_uses(revision,receipt,edited) VALUES(?,?,?)
               ON CONFLICT(revision,receipt) DO NOTHING""",
            (entry["revision"], current.owner, int(text != entry["answer"])),
        )
    site_reply.save(store, db, current, "reviewed", text=text)
    return {"ok": True}

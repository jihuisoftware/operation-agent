"""Corroborate a prior native field handoff from an explicitly re-read public article."""
from datetime import UTC, datetime
import hashlib
import json
import re
import time
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_draft_origins(
    effect TEXT PRIMARY KEY REFERENCES web_draft_transfers(effect) ON DELETE CASCADE,
    owner TEXT NOT NULL, words TEXT NOT NULL, UNIQUE(owner,words));
CREATE TABLE IF NOT EXISTS web_draft_checks(
    effect TEXT PRIMARY KEY REFERENCES web_draft_transfers(effect) ON DELETE CASCADE,
    address TEXT NOT NULL, state TEXT NOT NULL, observed TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS draft_check_page ON web_draft_checks(address);
CREATE TRIGGER IF NOT EXISTS forget_purged_draft_checks AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM web_draft_checks WHERE effect IN (SELECT effect FROM web_draft_transfers WHERE topic=NEW.id);
    DELETE FROM web_draft_origins WHERE effect IN (SELECT effect FROM web_draft_transfers WHERE topic=NEW.id);
END;
"""
STALE = "原填写记录、网页账号或预览已变化，请重新核对"
UNKNOWN = "未找到当前主题、站点和账号的同文填写记录，请核对原文，不要重复提交"


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def owner_key(topic, target):
    return _hash([topic, target])


def remember(db, topic, target, effect, title, text):
    db.execute("INSERT INTO directory.web_draft_origins VALUES (?,?,?)",
               (effect, owner_key(topic, target), _hash(["", title, text])))


def recent_login(db, slot, site, worker):
    row = db.execute("SELECT record FROM directory.account_logins WHERE account_id=? AND platform=?",
                     (slot, site)).fetchone()
    login = json.loads(row[0]) if row else {}
    account = login.get("account_id", "")
    if (login.get("state") == "logged_in" and account and not account.startswith("web-")
            and login.get("worker") == worker and 0 <= time.time() - login["checked"] < 900):
        return login
    return None


def _owner(store, db, body, origin):
    from .web_automation import digest
    login = recent_login(db, body["account"], body["site"], body["worker"])
    if not login:
        return None
    actor = digest(login["account_id"])
    owner = owner_key(store.scope["id"], (origin, actor))
    return owner, login, actor


def offer(store, db, body, origin, decision):
    owner = _owner(store, db, body, origin)
    if not owner or not db.execute("SELECT 1 FROM directory.web_draft_origins WHERE owner=?", (owner[0],)).fetchone():
        return False
    decision["draft"] = _hash([owner[0], owner[1]["checked"]])
    return True


def bind(store, db, body, origin, pending, preview):
    if type(body["guard_version"]) is not int or body["guard_version"] != 1:
        raise ValueError(STALE)
    words = body["words"]
    owner = _owner(store, db, body, origin)
    if (not owner or body["principal"] != owner[2] or not isinstance(words, str)
            or not re.fullmatch("[0-9a-f]{64}", words)
            or preview.get("draft") != _hash([owner[0], owner[1]["checked"]])):
        raise ValueError(STALE)
    effect = find_effect(db, owner[0], body["path"], words)
    pending.update(detail="draft", draft=preview["draft"], effect=effect, words=words,
                   digest=preview["digest"], challenge=uuid4().hex)


def find_effect(db, owner, path, words):
    # A known public address can change in place. Corroborate the new text
    # before reporting the difference, never silently reassign the original.
    row = db.execute("""SELECT c.effect FROM directory.web_draft_checks c
        JOIN directory.web_draft_origins o ON o.effect=c.effect WHERE c.address=? AND o.owner=?
        AND c.state IN ('matched','changed','multiple')""", (_hash([owner, path]), owner)).fetchone()
    if not row:
        row = db.execute("SELECT effect FROM directory.web_draft_origins WHERE owner=? AND words=?",
                         (owner, words)).fetchone()
    if not row:
        raise ValueError(UNKNOWN)
    return row[0]


def validate(store, db, body, origin, pending):
    from .recycle_materials import blocked

    owner = _owner(store, db, body, origin)
    policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
    if (not owner or _hash([owner[0], owner[1]["checked"]]) != pending["draft"]
            or not policy["enabled"] or policy["paused"] or not policy["modules"]["research"]
            or blocked(db, origin + body["path"]) or time.time() >= pending["expires"]):
        raise ValueError(STALE)
    return owner


def _verdict(account, challenge, body, started):
    from .trial_byline import INSTANT, _author

    author = _author(account, challenge, body["author"])
    if author != "same":
        return author
    published = body["published"]
    if not published:
        return "unknown"
    if not isinstance(published, str) or not INSTANT.fullmatch(published) or published.endswith("-00:00"):
        raise ValueError(STALE)
    instant = datetime.fromisoformat(published)
    if instant > datetime.now(UTC):
        return "unknown"
    return "earlier" if instant < datetime.fromtimestamp(int(started), UTC) else "matched"


def compare(store, db, body, origin, pending):
    owner, login, actor = validate(store, db, body, origin, pending)
    if body["principal"] != actor or body["words"] != pending["words"] or body["digest"] != pending["digest"]:
        raise ValueError(STALE)
    return record(db, store.scope["id"], body, owner, login["account_id"], pending["challenge"], pending["effect"])


def record(db, topic, body, owner, account, challenge, effect):
    from .policy import now_iso

    row = db.execute("""SELECT t.started,c.address,c.state,o.words FROM directory.web_draft_transfers t
            JOIN directory.web_draft_origins o ON o.effect=t.effect
            LEFT JOIN directory.web_draft_checks c ON c.effect=t.effect
            WHERE t.topic=? AND t.effect=? AND o.owner=?""",
            (topic, effect, owner)).fetchone()
    if not row:
        raise ValueError(STALE)
    address = _hash([owner, body["path"]])
    state = _verdict(account, challenge, body, row["started"])
    if row["words"] != body["words"]:
        if row["address"] != address:
            raise ValueError(STALE)
        state = "changed"
    if row["state"] == "multiple" or (state == "matched" and row["state"] == "matched" and row["address"] != address):
        state = "multiple"
    observed = now_iso()
    # An unrelated reprint must not displace a corroborated original.
    if not row["address"] or row["address"] == address or state in ("matched", "multiple"):
        db.execute("INSERT OR REPLACE INTO directory.web_draft_checks VALUES (?,?,?,?)",
                   (effect, address, state, observed))
    return {"state": state, "observed_at": observed}

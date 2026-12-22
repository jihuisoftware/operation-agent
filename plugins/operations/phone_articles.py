"""Explicit Android URL sightings. Never fetch a phone URL or infer a matching body."""
import hashlib
import json
import re
import time
from uuid import UUID, uuid4

from . import phone_review, search_materials
from .business_run import active
from .manual_platforms import learning_origin, selected_topic
from .policy import now_iso, stored_policy
from .web_control import block_reason, scope_account

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_article_refs(
 id TEXT PRIMARY KEY, event TEXT UNIQUE NOT NULL, topic TEXT NOT NULL, account TEXT NOT NULL, site TEXT NOT NULL,
 binding TEXT NOT NULL, device TEXT NOT NULL, address TEXT NOT NULL, source_id TEXT, received TEXT NOT NULL,
 expires REAL NOT NULL, withdrawn INTEGER NOT NULL DEFAULT 0,
 FOREIGN KEY(topic,account,site) REFERENCES search_lessons(topic,account,site) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS phone_article_topic ON phone_article_refs(topic,account,source_id,withdrawn);
CREATE TABLE IF NOT EXISTS phone_article_labels(
 id TEXT PRIMARY KEY REFERENCES phone_article_refs(id) ON DELETE CASCADE,
 phone INTEGER NOT NULL, sequence INTEGER NOT NULL, route TEXT);
CREATE TABLE IF NOT EXISTS retired_article_events(event TEXT PRIMARY KEY);
-- Keep the legacy INSERT shape. Older clients can still add shares during rollback.
CREATE TRIGGER IF NOT EXISTS article_number AFTER INSERT ON phone_article_refs BEGIN
 INSERT INTO phone_article_labels(id,phone,sequence)
 SELECT NEW.id,coalesce(max(CASE WHEN r.device=NEW.device AND r.withdrawn=0 THEN l.phone END),
                       coalesce(max(l.phone),0)+1),coalesce(max(l.sequence),0)+1
 FROM phone_article_refs r JOIN phone_article_labels l ON l.id=r.id
 WHERE r.topic=NEW.topic AND r.account=NEW.account AND r.site=NEW.site;
END;
CREATE TRIGGER IF NOT EXISTS article_label_withdraw AFTER UPDATE OF withdrawn ON phone_article_refs
WHEN NEW.withdrawn=1 BEGIN
 UPDATE phone_article_labels SET route=NULL WHERE id=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS article_event_retire AFTER DELETE ON phone_article_refs BEGIN
 INSERT OR IGNORE INTO retired_article_events VALUES(OLD.event);
 DELETE FROM phone_article_labels WHERE id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS article_event_guard BEFORE INSERT ON phone_article_refs
WHEN EXISTS(SELECT 1 FROM retired_article_events WHERE event=NEW.event) BEGIN
 SELECT RAISE(ABORT,'手机文章线索已撤回');
END;
-- Existing shares have no reliable route snapshot. Never infer it from today's rule.
WITH original AS (
 SELECT id,topic,account,site,rowid AS n,withdrawn,
        min(rowid) OVER (PARTITION BY topic,account,site,device) AS first_seen
 FROM phone_article_refs WHERE NOT EXISTS(SELECT 1 FROM phone_article_labels)
)
INSERT INTO phone_article_labels(id,phone,sequence)
 SELECT id,dense_rank() OVER (PARTITION BY topic,account,site ORDER BY withdrawn,first_seen),
           row_number() OVER (PARTITION BY topic,account,site ORDER BY n)
 FROM original;
CREATE TABLE IF NOT EXISTS approved_web_articles(
 topic TEXT NOT NULL, account TEXT NOT NULL, site TEXT NOT NULL, address TEXT NOT NULL, source_id TEXT NOT NULL,
 PRIMARY KEY(topic,account,site,address),
 FOREIGN KEY(topic,account,site) REFERENCES search_lessons(topic,account,site) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS phone_article_remove AFTER UPDATE OF data ON search_lessons
WHEN json_type(OLD.data,'$.article') IS NOT NULL AND json_type(NEW.data,'$.article') IS NULL BEGIN
 DELETE FROM phone_article_refs WHERE topic=OLD.topic AND account=OLD.account AND site=OLD.site;
 DELETE FROM approved_web_articles WHERE topic=OLD.topic AND account=OLD.account AND site=OLD.site;
END;
""" + search_materials.SCHEMA
BASE = {"action", "account", "epoch"}
SHARE = {"site", "event", "binding", "device", "origin", "route", "address", "review"}
MATERIALS = {"review_material": {"id", "source"}, "pin_material": {"id", "source", "review"},
             "unpin_material": {"id", "source", "review"}}
EXTRA = {"prepare": {"site"}, "list": set(), "withdraw": {"id"}, "withdraw_expired": {"snapshot"},
         "receive": SHARE, "receipt": SHARE, **MATERIALS}
STALE = "业务、账号或正文规则已变化，请重新核对"
ERASE = " SET withdrawn=1,device='',address='',binding='',received='',expires=0,source_id=NULL "


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _owner(store, db):
    scope = store.scope
    if not scope or not store.workspace or scope_account(store, db) != scope["account"]:
        raise ValueError(STALE)
    return scope["id"], scope["account"]


def _binding(store, db, site, revision):
    from .article_lessons import scope_stamp
    stamp = scope_stamp(store, db, "phone-article")
    return _digest(json.dumps([str(store.workspace.root), store.scope["run_epoch"], *_owner(store, db),
                               site, revision, stamp]))


def _prepare(store, db, site):
    if not active(store, db) or not selected_topic(store, db) or block_reason(db):
        raise ValueError(STALE)
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    if not policy["enabled"] or policy["paused"] or not policy["modules"]["research"]:
        raise ValueError("请先启用当前主题的资料采集")
    topic, account = _owner(store, db)
    origin = learning_origin(db, site, account)
    row = db.execute("""SELECT revision,data FROM directory.search_lessons
                       WHERE topic=? AND account=? AND site=?""", (topic, account, site)).fetchone()
    lesson = json.loads(row["data"]) if row else {}
    article = lesson.get("article", {})
    if (not lesson.get("rule") or lesson.get("passes") != 2 or lesson.get("paused") or lesson.get("blocked")
            or article.get("passes") != 2 or article.get("blocked")):
        raise ValueError("请先在运营画面验证该网站的搜索和正文规则")
    # The confirmation expires on navigation, unlike an already accepted share.
    return {"origin": origin, "topic": store.scope["name"], "route": article["rule"]["route"],
            "review": phone_review.stamp(store, db, "article", site),
            "binding": _binding(store, db, site, row["revision"])}


def _match(store, db, body, ready):
    # A restored or imported source can carry a plausible origin tag. Only an
    # explicit confirmation on this installation establishes the site binding.
    row = db.execute("""SELECT o.id,json_extract(o.data,'$.url') AS url FROM directory.approved_web_articles a
        JOIN objects o ON o.id=a.source_id WHERE a.topic=? AND a.account=? AND a.site=? AND a.address=?
        AND o.kind='source' AND json_extract(o.data,'$.visibility')='public'
        AND coalesce(json_extract(o.data,'$.revoked'),0)=0""",
        (*_owner(store, db), body["site"], body["address"])).fetchone()
    prefix = ready["origin"] + "/" + ready["route"] + "/"
    if row and row["url"].startswith(prefix) and _digest(row["url"]) == body["address"]:
        return row["id"]
    return None


def _receipt(db, identity):
    row = db.execute("""SELECT l.phone,l.sequence,r.source_id,o.id AS present
        FROM directory.phone_article_refs r JOIN directory.phone_article_labels l USING(id)
        LEFT JOIN objects o ON o.id=r.source_id AND o.kind='source'
        WHERE r.id=? AND r.withdrawn=0""", (identity,)).fetchone()
    state = "linked" if row["present"] else "unavailable" if row["source_id"] else "waiting"
    return {"state": state, "phone": row["phone"], "sequence": row["sequence"]}


def result_markers(store, db, site, urls, *, booking=None):
    """Read local matches for an approved result set, without sharing device or source IDs."""
    try:
        ready = _prepare(store, db, site)
    except ValueError:
        return {}
    output = {}
    for index, url in urls.items():
        address = _digest(url)
        linked = _match(store, db, {"address": address, "site": site}, ready)
        if linked and booking:
            search_materials.record(store, db, site, address, ready["binding"], booking)
        shares = db.execute("""SELECT count(*) FROM directory.phone_article_refs
            WHERE topic=? AND account=? AND site=? AND address=? AND binding=? AND withdrawn=0
            AND (source_id=? OR (source_id IS NULL AND expires>?))""",
            (*_owner(store, db), site, address, ready["binding"], linked, time.time())).fetchone()[0]
        output[index] = {"saved": bool(linked), "shares": shares}
    return output


def _share(store, db, body):
    if (any(not re.fullmatch("[a-f0-9]{64}", body[k]) for k in ("origin", "address", "device", "binding"))
            or str(UUID(body["event"], version=4)) != body["event"]):
        raise ValueError("手机文章线索格式错误")
    ready = _prepare(store, db, body["site"])
    phone_review.require(body, ready["review"])
    if (ready["binding"] != body["binding"] or ready["route"] != body["route"]
            or _digest(ready["origin"]) != body["origin"]):
        raise ValueError(STALE)
    topic, account = _owner(store, db)
    event = _digest(body["event"])
    if db.execute("SELECT 1 FROM directory.retired_article_events WHERE event=?", (event,)).fetchone():
        return {"state": "withdrawn"}
    old = db.execute("SELECT * FROM directory.phone_article_refs WHERE event=?", (event,)).fetchone()
    if old:
        if (old["topic"], old["account"], old["site"]) != (topic, account, body["site"]):
            raise ValueError(STALE)
        if old["withdrawn"]:
            return {"state": "withdrawn"}
        if any(old[k] != body[k] for k in ("address", "device", "binding")):
            raise ValueError(STALE)
        if not old["source_id"] and old["expires"] <= time.time():
            raise ValueError("线索已过期，请重新分享")
        return _receipt(db, old["id"])
    if body["action"] == "receipt":
        # A timed-out writer might still commit. Even a full list cannot
        # establish the outcome of an earlier attempt.
        return {"state": "unknown"}
    count = db.execute("""SELECT count(*) FROM directory.phone_article_refs
        WHERE topic=? AND account=? AND withdrawn=0""", (topic, account)).fetchone()[0]
    if count >= 100:
        return {"state": "full"}
    source = _match(store, db, body, ready)
    identity = uuid4().hex
    db.execute("""INSERT INTO directory.phone_article_refs VALUES(?,?,?,?,?,?,?,?,?,?,?,0)""",
               (identity, event, topic, account, body["site"], body["binding"], body["device"],
                body["address"], source, now_iso(), time.time() + 86400))
    db.execute("UPDATE directory.phone_article_labels SET route=? WHERE id=?", (ready["route"], identity))
    return _receipt(db, identity)


def link(store, db, site, revision, url, identity):
    db.execute("""INSERT INTO directory.approved_web_articles VALUES (?,?,?,?,?)
        ON CONFLICT(topic,account,site,address) DO UPDATE SET source_id=excluded.source_id""",
        (*_owner(store, db), site, _digest(url), identity))
    db.execute("""UPDATE directory.phone_article_refs SET source_id=? WHERE topic=? AND account=? AND site=?
        AND binding=? AND address=? AND source_id IS NULL AND withdrawn=0 AND expires>?""",
               (identity, *_owner(store, db), site, _binding(store, db, site, revision), _digest(url), time.time()))


def _approved_words(row, draft):
    from urllib.parse import urlsplit
    from .article_sources import source_id

    # Refresh and repair may change a source in place after the original approval.
    try:
        original = source_id(row["topic_name"], row["day"], row["url"],
                             {"path": urlsplit(row["url"]).path, "title": draft["title"], "text": draft["body"]})
    except ValueError:
        return False
    return row["source_id"] == original


def matching_articles(store, db, draft, since):
    """Only saved words and explicit URL sightings after the same handoff can corroborate it."""
    from datetime import UTC, datetime
    from .recycle_materials import blocked

    after = datetime.fromtimestamp(since, UTC).isoformat(timespec="microseconds")
    rows = db.execute("""SELECT r.id,r.site,r.binding,r.address,r.source_id,json_extract(o.data,'$.url') AS url,
        json_extract(o.data,'$.scope_topic') AS topic_name,json_extract(o.data,'$.day') AS day
        FROM directory.phone_article_refs r
        JOIN directory.approved_web_articles a USING(topic,account,site,address,source_id)
        JOIN objects o ON o.id=a.source_id AND o.kind='source'
        WHERE r.topic=? AND r.account=? AND r.withdrawn=0 AND r.received>=?
          AND json_extract(o.data,'$.collected_at')>=?
          AND json_extract(o.data,'$.title')=? AND json_extract(o.data,'$.text')=?
          AND json_extract(o.data,'$.visibility')='public'
          AND NOT coalesce(json_extract(o.data,'$.revoked'),0)
          AND NOT coalesce(json_extract(o.data,'$.truncated'),0)
        ORDER BY r.received DESC,r.id""", (*_owner(store, db), after, after, draft["title"], draft["body"]))
    sites = {}
    for row in rows:
        site, url = row["site"], row["url"]
        if site not in sites:
            try:
                sites[site] = _prepare(store, db, site)
            except ValueError:
                # A removed platform, paused rule or disabled research hides its earlier leads.
                sites[site] = None
        current = sites[site]
        if (current and row["binding"] == current["binding"] and isinstance(url, str)
                and url.startswith(current["origin"] + "/" + current["route"] + "/")
                and _digest(url) == row["address"] and _approved_words(row, draft) and not blocked(db, url)):
            yield row


def summary(store, db, identity):
    if not store.workspace:
        return None
    row = db.execute("""SELECT count(*),count(DISTINCT device),max(received) FROM directory.phone_article_refs
        WHERE topic=? AND account=? AND source_id=? AND withdrawn=0""", (*_owner(store, db), identity)).fetchone()
    return {"shares": row[0], "devices": row[1], "latest": row[2]} if row[0] else None


def catalog(store, db):
    if not store.workspace:
        return {}
    count = db.execute("""SELECT count(*) FROM directory.phone_article_refs
                         WHERE topic=? AND account=? AND withdrawn=0""", _owner(store, db)).fetchone()[0]
    return {"phone_articles": {"count": count, "account": store.scope["account"], "topic": store.scope["id"],
                               "epoch": store.scope["run_epoch"], "supports_reuse": True}} if count else {}


def _entries(store, db):
    from .manual_platforms import pages

    items = []
    now = time.time()
    names = {site["id"]: site["name"] for site in pages(db, store.scope["account"])}
    bindings = {}
    for row in db.execute("""SELECT r.id,r.site,r.received,r.binding,r.expires,r.source_id,
             l.revision,o.id AS present,n.phone,n.sequence,n.route FROM directory.phone_article_refs r
             JOIN directory.search_lessons l USING(topic,account,site)
             JOIN directory.phone_article_labels n ON n.id=r.id
             LEFT JOIN objects o ON o.id=r.source_id AND o.kind='source'
             WHERE r.topic=? AND r.account=? AND r.withdrawn=0 ORDER BY r.rowid DESC""", _owner(store, db)):
        key = row["site"]
        if key not in bindings:
            bindings[key] = _binding(store, db, key, row["revision"])
        item = {"id": row["id"], "name": names.get(key, "已移除的平台"), "received": row["received"],
                "phone": row["phone"], "sequence": row["sequence"], "route": row["route"]}
        if row["present"]:
            item.update(state="linked", source_id=row["source_id"])
        elif row["source_id"]:
            item["state"] = "unavailable"
        elif row["expires"] <= now or row["binding"] != bindings[key]:
            item["state"] = "expired"
        else:
            item["state"] = "waiting"
        items.append(item)
    expired = [item["id"] for item in items if item["state"] == "expired"]
    return items, expired


def _list(store, db):
    items, expired = _entries(store, db)
    if expired:
        return {"items": items, "expired_snapshot": _digest(json.dumps(expired))}
    return {"items": items}


def _withdraw_expired(store, db, snapshot):
    # Recompute under the write lock. A count alone would allow a different
    # set of shares to disappear while the confirmation dialog is open.
    _, expired = _entries(store, db)
    if not expired or _digest(json.dumps(expired)) != snapshot:
        raise ValueError("过期线索已变化，请刷新线索后重新确认")
    db.executemany("UPDATE directory.phone_article_refs" + ERASE + "WHERE id=?",
                   [(identity,) for identity in expired])
    return {"withdrawn": len(expired)}


def _material(store, db, body):
    from . import article_sources, source_library
    stale = "手机线索、网站授权或网页资料已变化，请刷新线索后核对原文"
    row = db.execute("""SELECT r.site,r.binding,r.address,n.route,o.id,o.data
        FROM directory.phone_article_refs r
        JOIN directory.phone_article_labels n ON n.id=r.id
        JOIN directory.approved_web_articles a USING(topic,account,site,address,source_id)
        JOIN objects o ON o.id=r.source_id AND o.kind='source'
        WHERE r.topic=? AND r.account=? AND r.id=? AND r.source_id=? AND r.withdrawn=0""",
        (*_owner(store, db), body["id"], body["source"])).fetchone()
    if not row:
        raise ValueError(stale)
    ready = _prepare(store, db, row["site"])
    source = json.loads(row["data"])
    if (row["binding"] != ready["binding"] or row["route"] != ready["route"]
            or source.get("state") != "read" or not article_sources.intact(db, row, source, ready)):
        raise ValueError(stale)
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    topic = json.loads(raw)["topic"]
    state = source_library.reuse_state(db, topic, row["id"])

    def review(pin):
        return phone_review.stamp(store, db, "article-material", body["id"], row["id"], row["binding"], pin)

    if body["action"] != "review_material":
        phone_review.require(body, review(state))
        enabled = body["action"] == "pin_material"
        if bool(state.get("enabled")) == enabled:
            raise ValueError("复用状态已变化，请重新核对")
        state = source_library.reuse_locked(db, row["id"], dict(version=version, enabled=enabled))
    return dict(id=body["id"], source=row["id"], selected=bool(state.get("enabled")), review=review(state),
                topic=topic, title=source["title"], excerpt=source["text"][:240], day=source["day"], url=source["url"])


def handle(store, body):
    action = body.get("action")
    if (not isinstance(action, str) or action not in EXTRA or body.keys() != BASE | EXTRA[action]
            or any(not isinstance(body[k], str) or not 0 < len(body[k]) <= 128 for k in body.keys() - {"epoch"})
            or not store.workspace or type(body["epoch"]) is not int or body["epoch"] != store.scope["run_epoch"]
            or body["account"] != store.scope["account"]):
        raise ValueError(STALE)
    with store.connection() as db:
        db.execute("BEGIN" if action in ("prepare", "list", "receipt", "review_material") else "BEGIN IMMEDIATE")
        if action in MATERIALS:
            return _material(store, db, body)
        if action == "prepare":
            return _prepare(store, db, body["site"])
        if action in ("receive", "receipt"):
            return _share(store, db, body)
        if action == "list":
            return _list(store, db)
        if action == "withdraw_expired":
            return _withdraw_expired(store, db, body["snapshot"])
        changed = db.execute("UPDATE directory.phone_article_refs" + ERASE + "WHERE topic=? AND account=? AND id=?",
                             (*_owner(store, db), body["id"]))
        if not changed.rowcount:
            raise ValueError("手机线索不存在")
        return {"state": "withdrawn"}

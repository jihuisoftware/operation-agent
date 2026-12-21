"""Recall approved local sources matched during an appointment, never grant a new web read."""
from datetime import UTC, datetime
import json
from urllib.parse import urlsplit

from . import article_sources, phone_review, source_library
from .operator_memory import identity
from .policy import local_day
from .recycle_materials import blocked

SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled_source_hits(
    topic TEXT NOT NULL, account TEXT NOT NULL, site TEXT NOT NULL, address TEXT NOT NULL,
    batch TEXT NOT NULL, binding TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(topic,account,site,address,at),
    FOREIGN KEY(topic,account,site,address)
        REFERENCES approved_web_articles(topic,account,site,address) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS scheduled_source_replace AFTER UPDATE OF source_id ON approved_web_articles
WHEN OLD.source_id IS NOT NEW.source_id BEGIN
    DELETE FROM scheduled_source_hits WHERE topic=OLD.topic AND account=OLD.account
        AND site=OLD.site AND address=OLD.address;
END;
CREATE TRIGGER IF NOT EXISTS scheduled_source_forget AFTER DELETE ON approved_web_articles BEGIN
    DELETE FROM scheduled_source_hits WHERE topic=OLD.topic AND account=OLD.account
        AND site=OLD.site AND address=OLD.address;
END;
CREATE TRIGGER IF NOT EXISTS scheduled_source_reset AFTER UPDATE OF data ON search_lessons
WHEN json_extract(OLD.data,'$.booking.batch') IS NOT json_extract(NEW.data,'$.booking.batch')
    OR OLD.revision!=NEW.revision BEGIN
    DELETE FROM scheduled_source_hits WHERE topic=OLD.topic AND account=OLD.account AND site=OLD.site;
END;
"""
FIELDS = {"schedule_sources": {"revision", "id"},
          "schedule_pin": {"revision", "id", "source", "enabled", "review"}}
STALE = "本组搜索、资料版本或复用状态已变化，请重新查看"


def record(store, db, site, address, binding, booking):
    if not booking.get("batch") or booking["state"] != "success":
        return
    db.execute("""INSERT OR IGNORE INTO directory.scheduled_source_hits VALUES(?,?,?,?,?,?,?)""",
               (store.scope["id"], store.scope["account"], site, address, booking["batch"], binding, booking["at"]))
    booking["matched"] = True


def _intact(db, row, source, ready):
    from .phone_articles import _digest
    url = source.get("url")
    prefix = ready["origin"] + "/" + ready["route"] + "/"
    if (not isinstance(url, str) or not url.startswith(prefix) or _digest(url) != row["address"]
            or source.get("visibility") != "public" or source.get("revoked") or source.get("truncated")
            or blocked(db, url)):
        return False
    try:
        expected = article_sources.source_id(source.get("scope_topic"), source.get("day"), url,
            {"path": urlsplit(url).path, "title": source.get("title"), "text": source.get("text")})
    except ValueError:
        return False
    return expected == row["id"]


def _matches(store, db, body, booking, ready):
    key = (store.scope["id"], store.scope["account"], body["site"])
    rows = db.execute("""SELECT o.id,o.data,h.address,group_concat(h.at) AS times,
        (SELECT count(*) FROM directory.phone_article_refs r WHERE r.topic=h.topic AND r.account=h.account
          AND r.site=h.site AND r.source_id=o.id AND r.binding=h.binding AND r.withdrawn=0) AS shares
        FROM directory.scheduled_source_hits h
        JOIN directory.approved_web_articles a USING(topic,account,site,address)
        JOIN objects o ON o.id=a.source_id AND o.kind='source'
        WHERE h.topic=? AND h.account=? AND h.site=? AND h.batch=? AND h.binding=?
        GROUP BY h.address ORDER BY min(h.at),h.address""", (*key, booking["batch"], ready["binding"]))
    for row in rows:
        source = json.loads(row["data"])
        if _intact(db, row, source, ready):
            yield row, source


def _list(store, db, body, booking, ready, topic):
    items = []
    for row, source in _matches(store, db, body, booking, ready):
        pin = db.execute("SELECT data FROM objects WHERE kind='source_pin' AND id=?",
                         (source_library.pin_key(db, topic, row["id"]),)).fetchone()
        state = json.loads(pin[0]) if pin else {}
        times = sorted(row["times"].split(","))
        review = identity(ready["review"], ready["binding"], body["session"], booking["id"], row["id"],
                          times, state, row["shares"])
        items.append(dict(id=row["id"], title=source["title"], excerpt=source["text"][:240], url=source["url"],
                          day=source["day"], selected=bool(state.get("enabled")), review=review, times=times,
                          shares=row["shares"]))
    return items


def handle(store, db, body, lesson):
    from . import phone_articles, search_schedule
    item = lesson.get("booking", {})
    stamp = search_schedule.now()
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(raw)
    if (not item.get("batch") or item["id"] != body["id"]
            or item["day"] != local_day(policy, datetime.fromtimestamp(stamp, UTC))
            or search_schedule.public(item, stamp)["state"] in ("waiting", "running")):
        raise ValueError(STALE)
    ready = phone_articles._prepare(store, db, body["site"])
    items = _list(store, db, body, item, ready, policy["topic"])
    if body["action"] == "schedule_pin":
        source = next((entry for entry in items if entry["id"] == body["source"]), None)
        if not source or type(body["enabled"]) is not bool or source["selected"] == body["enabled"]:
            raise ValueError(STALE)
        phone_review.require(body, source["review"])
        source_library.reuse_locked(db, body["source"], dict(version=version, enabled=body["enabled"]))
        items = _list(store, db, body, item, ready, policy["topic"])
    return {"materials": items}

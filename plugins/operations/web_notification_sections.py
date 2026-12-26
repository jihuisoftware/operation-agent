"""One independent notification lesson per semantic section, alongside single-list clients."""
import json
from uuid import uuid4

from . import web_lessons

# An older plugin replaces preferences and single-list lessons directly. Enforce
# the same revocations even while only the old process has this database open.
SCHEMA = """
CREATE TABLE IF NOT EXISTS web_notification_sections(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    account TEXT NOT NULL, site TEXT NOT NULL, principal TEXT NOT NULL, channel TEXT NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(topic,account,site,principal,channel));
CREATE TRIGGER IF NOT EXISTS erase_purged_notification_sections AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM web_notification_sections WHERE topic=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS remove_site_notification_sections AFTER INSERT ON preferences
WHEN NEW.id GLOB 'manual-platforms:*' AND json_type(NEW.data)='array' BEGIN
    DELETE FROM web_notification_sections
    WHERE 'manual-platforms:'||account=NEW.id AND NOT EXISTS(
        SELECT 1 FROM json_each(NEW.data) AS page WHERE json_extract(page.value,'$.id')=web_notification_sections.site
    );
END;
CREATE TRIGGER IF NOT EXISTS freeze_sections_on_single_teaching AFTER INSERT ON web_notification_lessons
WHEN json_type(NEW.data,'$.rule')='object' AND NOT coalesce(json_extract(NEW.data,'$.blocked'),0) BEGIN
    UPDATE web_notification_sections
    SET data=json_set(data,'$.blocked',json('true'),'$.revision',lower(hex(randomblob(16))))
    WHERE topic=NEW.topic AND account=NEW.account AND site=NEW.site AND principal=NEW.principal
          AND json_type(data,'$.rule')='object';
END;
"""
CHANNELS = {f"{area}:{purpose}" for area in ("main", "articles", "videos", "posts")
            for purpose in ("comments", "replies", "combined")}
INVALID = "仅支持已添加网站的评论通知列表"


def _rule(rule, *, typed=False):
    base = {"path_digest", "list", "body", "marker"}
    if (not isinstance(rule, dict) or not web_lessons.fingerprint(rule.get("path_digest"))
            or rule.get("list") not in ("ul", "ol", "list")
            or rule.get("marker") not in ("comment", "id", "notification") or rule.get("body") not in ("p", "marked")):
        raise ValueError(INVALID)
    if not typed and set(rule) == base:
        return None
    if (set(rule) != base | {"channel"} or not isinstance(rule["channel"], str)
            or rule["channel"] not in CHANNELS):
        raise ValueError(INVALID)
    return rule["channel"]


def validate(body):
    if body["action"] != "choices":
        _rule(body["rule"], typed=body["action"] == "locate")
        return
    rules = body["rule"]
    if not isinstance(rules, list) or not 2 <= len(rules) <= 3:
        raise ValueError(INVALID)
    if len({_rule(rule, typed=True) for rule in rules}) != len(rules):
        raise ValueError("请仅选择用途能够明确区分的评论栏目")


def load(db, key, rule):
    previous = db.execute("SELECT data FROM directory.web_notification_lessons WHERE " + web_lessons.KEY, key).fetchone()
    single = json.loads(previous[0]) if previous else {}
    if "channel" not in rule:
        if db.execute("SELECT 1 FROM directory.web_notification_sections WHERE " + web_lessons.KEY, key).fetchone():
            raise ValueError("已按栏目分别教学，请使用支持分栏的桌面端")
        return single, None
    row = db.execute("SELECT data FROM directory.web_notification_sections WHERE " + web_lessons.KEY +
                     " AND channel=?", (*key, rule["channel"])).fetchone()
    legacy = single if single.get("rule") and not single.get("blocked") else None
    return json.loads(row[0]) if row else {}, legacy


def _single(db, key, state):
    state["revision"] = uuid4().hex
    db.execute("INSERT OR REPLACE INTO directory.web_notification_lessons VALUES (?,?,?,?,?)",
               (*key, json.dumps(state)))


def save(db, key, rule, state, legacy):
    if "channel" not in rule:
        _single(db, key, state)
        return
    # A pre-section review cannot authorize a different list with the same markup.
    # Retain the old layout, frozen, for installations rolled back to the previous schema.
    if legacy:
        _single(db, key, {**legacy, "blocked": True})
    state["revision"] = uuid4().hex
    db.execute("INSERT OR REPLACE INTO directory.web_notification_sections VALUES (?,?,?,?,?,?)",
               (*key, rule["channel"], json.dumps(state)))

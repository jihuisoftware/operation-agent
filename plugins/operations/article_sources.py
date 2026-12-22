"""Save a separately approved, bounded public excerpt without fetching a page."""
import hashlib
import json
from urllib.parse import urlsplit

from . import collection_ledger
from .lesson_privacy import sensitive
from .policy import local_day, now_iso, stored_policy


def fingerprint(body):
    title, text = body["title"], body["text"]
    if (not isinstance(title, str) or not isinstance(text, str) or not 1 <= len(title) <= 160
            or not 20 <= len(text) <= 6000 or title != title.strip() or text != text.strip()
            or "\n" in title or sensitive(title + "\n" + text)):
        raise ValueError("正文格式不符或含敏感信息，不能加入资料")
    data = json.dumps([body["path"], title, text], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def source_id(topic, day, url, body):
    return hashlib.sha256(json.dumps([topic, day, url, fingerprint(body)]).encode()).hexdigest()


def intact(db, row, source, ready):
    """Compare the approved edition, not just its address or mutable source fields."""
    from .recycle_materials import blocked
    url = source.get("url")
    prefix = ready["origin"] + "/" + ready["route"] + "/"
    if (not isinstance(url, str) or not url.startswith(prefix) or hashlib.sha256(url.encode()).hexdigest() != row["address"]
            or source.get("visibility") != "public" or source.get("revoked") or source.get("truncated")
            or blocked(db, url)):
        return False
    try:
        expected = source_id(source.get("scope_topic"), source.get("day"), url,
                             {"path": urlsplit(url).path, "title": source.get("title"), "text": source.get("text")})
    except ValueError:
        return False
    return expected == row["id"]


def save(store, db, url, body, version):
    from .source_documents import prepared
    from .collection_revisit import save_observation
    from .organization_reuse import RULE
    from .recycle_materials import blocked
    from .workspace_execution import charge

    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    if not policy["enabled"] or policy["paused"] or not policy["modules"]["research"] or not policy["topic"]:
        raise ValueError("请先启用当前主题的资料采集")
    if blocked(db, url):
        raise ValueError("该链接已设置为不再采集")
    topic = policy["topic"]
    day = local_day(policy)
    identity = source_id(topic, day, url, body)
    if db.execute("SELECT 1 FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone():
        return identity
    if not collection_ledger.admit_read(db, topic, url, None, None):
        raise ValueError("当前页面正在采集，请稍后重试")
    key = "collection-budget:" + day
    row = db.execute("SELECT data FROM objects WHERE id=?", (key,)).fetchone()
    budget = json.loads(row[0]) if row else {"day": day, "used": 0, "rechecks": 0}
    if budget["used"] >= policy["limits"]["source"]:
        raise ValueError("已达到当日资料采集额度")
    document = prepared(body["text"])
    if not document["fingerprint"] or document["text"] != body["text"]:
        raise ValueError("正文中存在页面标记，无法确认原文")
    charge(store, db, day, "source")
    budget["used"] += 1
    collection_ledger.write(store, db, "collection_budget", key, budget)
    record = {**document, "day": day, "url": url, "original_url": url, "title": body["title"],
              "collected_at": now_iso(), "state": "read", "images": [], "scope_topic": topic,
              "visibility": "public", "attempts": 1, "summary": "", "organization_protocol": RULE,
              "origins": [{"type": "manual_article", "version": version}]}
    collection_ledger.write(store, db, "source", identity, record)
    save_observation(db, record, identity, 0)
    return identity

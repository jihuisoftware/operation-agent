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
    return _source_id(topic, day, url, fingerprint(body))


def _source_id(topic, day, url, checksum):
    return hashlib.sha256(json.dumps([topic, day, url, checksum]).encode()).hexdigest()


def _saved_digest(db, identity, source, url):
    from .recycle_materials import blocked

    if (not isinstance(url, str) or source.get("url") != url or source.get("visibility") != "public"
            or source.get("revoked") or source.get("truncated") or blocked(db, url)):
        return None
    try:
        checksum = fingerprint(dict(path=urlsplit(url).path, title=source.get("title"), text=source.get("text")))
    except ValueError:
        return None
    expected = _source_id(source.get("scope_topic"), source.get("day"), url, checksum)
    return checksum if expected == identity else None


def intact(db, row, source, ready):
    """Compare the approved edition, not just its address or mutable source fields."""
    url = source.get("url")
    prefix = ready["origin"] + "/" + ready["route"] + "/"
    if not isinstance(url, str) or not url.startswith(prefix) or hashlib.sha256(url.encode()).hexdigest() != row["address"]:
        return False
    return _saved_digest(db, row["id"], source, url) is not None


def receipt(db, origin, decision, endpoint, checksum):
    row = db.execute("""SELECT o.data FROM objects o JOIN source_observations s ON s.source_id=o.id
                      WHERE o.kind='source' AND o.id=? AND s.operation='read' AND s.command_id=?
                      AND s.endpoint_id=?""",
                     (decision["source"], "read-" + decision["token"], endpoint)).fetchone()
    if row and isinstance(checksum, str):
        source = json.loads(row[0])
        url = source.get("url")
        if (isinstance(url, str) and url.startswith(origin + "/")
                and _saved_digest(db, decision["source"], source, url) == checksum):
            return {"source_id": decision["source"], "saved_digest": checksum}
    raise ValueError("未能核实本次入库结果，请查看当前主题的资料库")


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
    existing = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone()
    if existing:
        if _saved_digest(db, identity, json.loads(existing[0]), url) is None:
            raise ValueError("原资料内容或使用范围已变化，请先核对资料库")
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

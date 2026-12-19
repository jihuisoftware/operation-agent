"""Save a separately approved, bounded public excerpt without fetching a page."""
import hashlib
import json
import re

from . import collection_ledger
from .policy import local_day, now_iso, stored_policy

PRIVATE = re.compile(
    r"https?://|www\.|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[ -]?){7,}|"
    r"验证码|私信|密码|信用卡|银行卡|收款码|付款码|password|one.time.code|bearer\s|"
    r"(?:token|cookie|secret|api.key)\s*[:=]|[<>\x00-\x09\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]",
    re.IGNORECASE,
)


def fingerprint(body):
    title, text = body["title"], body["text"]
    if (not isinstance(title, str) or not isinstance(text, str) or not 1 <= len(title) <= 160
            or not 20 <= len(text) <= 6000 or title != title.strip() or text != text.strip()
            or "\n" in title or PRIVATE.search(title + "\n" + text)):
        raise ValueError("正文格式不符或含敏感信息，不能加入资料")
    data = json.dumps([body["path"], title, text], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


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
    identity = hashlib.sha256(json.dumps([topic, day, url, fingerprint(body)]).encode()).hexdigest()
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

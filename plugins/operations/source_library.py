"""Searchable collected materials and explicit cross-day reuse scoped to the active topic."""
from contextlib import nullcontext
import hashlib
import json

from .collection_validation import fingerprint as content_fingerprint
from .policy import local_day, now_iso
from .store import encoded


def pins(store, topic, *, db=None):
    with store.connection() if db is None else nullcontext(db) as connection:
        return {row[0] for row in connection.execute(
            "SELECT json_extract(data,'$.source_id') FROM objects WHERE kind='source_pin' "
            "AND json_extract(data,'$.scope_topic') COLLATE ops_topic=? AND json_extract(data,'$.enabled')=1", (topic,))}


def available_sources(store, policy, day, *, include_history=False, db=None):
    from .store_reads import objects

    selected = pins(store, policy["topic"], db=db)
    seen, rows = set(), []
    # Explicitly chosen material wins the bounded topic-model input budget.
    source_rows = store.objects("source") if db is None else objects(store, "source", db=db)
    sources = sorted(source_rows, key=lambda row: row["id"] not in selected)
    for row in sources:
        eligible = row["id"] in selected or (row.get("day") == day and row.get("scope_topic", policy["topic"]) == policy["topic"])
        eligible = eligible or (include_history and row.get('scope_topic') == policy['topic'])
        fingerprint = content_fingerprint(row.get("text", "")) or row["id"]
        if eligible and row.get("text") and fingerprint not in seen:
            seen.add(fingerprint)
            rows.append(row)
    return rows


def pin_key(db, topic, identity):
    canonical = db.execute('SELECT ops_topic_key(?)', (topic,)).fetchone()[0]
    return "source-pin:" + hashlib.sha256(encoded([canonical, identity]).encode()).hexdigest()


def reuse_state(db, topic, identity):
    row = db.execute("SELECT data FROM objects WHERE kind='source_pin' AND id=?",
                     (pin_key(db, topic, identity),)).fetchone()
    return json.loads(row[0]) if row else {}


def reuse(store, identity, body):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return reuse_locked(db, identity, body)


def reuse_locked(db, identity, body):
    if type(body.get("enabled")) is not bool:
        raise ValueError("请选择加入或移除")
    setting = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    if setting["version"] != body.get("version"):
        raise ValueError("运营规则已变更，请刷新素材库")
    topic = json.loads(setting["data"])["topic"]
    if not topic:
        raise ValueError("请先设置运营主题")
    row = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone()
    if not row or not json.loads(row[0]).get("text"):
        raise ValueError("来源不存在或未取得正文，不能用于选题")
    key = pin_key(db, topic, identity)
    data = {"source_id": identity, "scope_topic": topic, "enabled": body["enabled"], "updated": now_iso()}
    db.execute("INSERT OR REPLACE INTO objects VALUES (?, 'source_pin', ?, ?)", (key, encoded(data), now_iso()))
    return data


def catalog(store, query="", cursor=0, *, page=None, training=False):
    from .phone_articles import catalog as phone_catalog
    version, policy = store.policy()
    selected = pins(store, policy["topic"])
    with store.connection() as db:
        db.execute("BEGIN")
        articles = phone_catalog(store, db)
        condition = "kind='source' AND (?='' OR instr(lower(data),lower(?))>0)"
        total = db.execute("SELECT count(*) FROM objects WHERE " + condition, (query, query)).fetchone()[0]
        total_pages = max(1, (total + 23) // 24)
        if page is None:
            rows = db.execute("SELECT rowid,id,data FROM objects WHERE " + condition +
                              " AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT 25", (query, query, cursor, cursor)).fetchall()
        else:
            page = min(max(1, page), total_pages)
            rows = db.execute("SELECT rowid,id,data FROM objects WHERE " + condition +
                              " ORDER BY rowid DESC LIMIT 25 OFFSET ?", (query, query, (page - 1) * 24)).fetchall()
        if training:
            from .training.selections import offers
            articles.update(offers(store, db, policy, version, rows[:24]))
    with store.connection() as db:
        blocked=[r[0] for r in db.execute("SELECT json_extract(data,'$.url') FROM objects WHERE kind='source_block' ORDER BY created DESC")]
        latest = db.execute("SELECT data FROM objects WHERE kind='collection_run' AND json_extract(data,'$.scope_topic') COLLATE ops_topic=? ORDER BY created DESC LIMIT 1", (policy['topic'],)).fetchone()
    with store.connection() as db:
        cited={r[0] for r in db.execute("""SELECT DISTINCT ref.value FROM objects c,json_each(c.data,'$.source_ids') ref
            WHERE c.kind IN ('content','writing_draft','recycled_content','recycled_writing_draft')""")}
    items = []
    today=local_day(policy)
    for row in rows[:24]:
        item = json.loads(row["data"])
        items.append({**{k: item.get(k) for k in ("title", "url", "summary", "author", "published_at", "collected_at", "day", "state", "error", "scope_topic")},
                      "id": row["id"],"cleanup_reason": "" if row['id'] in selected or row['id'] in cited else cleanup_reason(item,today), "excerpt": item.get("text", "")[:500], "images": item.get("images", []), "selected": row["id"] in selected})
    return {**articles, "blocked":blocked,"version": version, "topic": policy["topic"], "total": total, "selected_count": len(selected),
            "page": page, "total_pages": total_pages,
            "latest_collection": json.loads(latest[0]) if latest else None, "items": items, "next_cursor": rows[23]["rowid"] if len(rows) > 24 else None}


def detail(store, identity):
    from .execution.observations import summary
    from .phone_articles import summary as phone_summary

    with store.connection() as db:
        db.execute("BEGIN")
        row = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone()
        if not row:
            raise ValueError("来源不存在")
        usages = [dict(r) for r in db.execute(
            "SELECT id,json_extract(data,'$.title') AS title,json_extract(data,'$.day') AS day FROM objects "
            "WHERE kind='content' AND EXISTS (SELECT 1 FROM json_each(objects.data,'$.source_ids') WHERE value=?) "
            "ORDER BY created DESC LIMIT 30", (identity,))]
        history = summary(db, identity)
        phone = phone_summary(store, db, identity)
    source = json.loads(row[0])
    source.pop("phone_links", None)
    if phone:
        source["phone_links"] = phone
    source.pop("web_observations", None)
    if history:
        source["web_observations"] = history
    return {**source, "id": identity, "content_versions": usages}


def cleanup_reason(item,today):
    from datetime import date, timedelta
    if not item.get("text") or item.get("state") in ("failed","unavailable"):
        return "无可用正文"
    if item.get("read_outcome")=="duplicate" or item.get("previous_source_id") and item.get("is_new") is False:
        return "重复采集"
    try:
        day=date.fromisoformat(item.get("day") or "")
    except (ValueError,TypeError):
        return ""
    if (date.fromisoformat(today)-day)>timedelta(days=90) and len(item["text"].strip())<120:
        return "超过 90 天的短资料"
    return ""

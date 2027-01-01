"""Resolve topic-owned text and evidence again before generation and handoff."""
import json
import re
from urllib.parse import urlsplit

from .. import analysis_publication
from ..publication_sources import document
from ..content_release import fingerprint
from ..operator_memory import identity
from ..revision_lineage import CURRENT
from ..writing_drafts import DraftConflict
from ..writing_origin import evidence


def articles(db, current, platform, article=None):
    condition = "AND c.id=?" if article else "ORDER BY c.rowid DESC LIMIT 150"
    query = f"SELECT c.id,c.data FROM objects c WHERE c.kind='content' AND {CURRENT} {condition}"
    for key, raw in db.execute(query, (article,) if article else ()):
        value = json.loads(raw)
        skill = value.get("writing_skill") or {}
        if value.get("debug_id") or not value.get("body") or not value.get("title"):
            continue
        if (skill.get("platform") or value.get("platform") or "xiaohongshu") != platform:
            continue
        if skill.get("scope") and skill["scope"] not in (current["key"], *current.get("prior_keys", [])):
            continue
        yield key, value


def read_article(db, prefs, platform, key):
    item = next(articles(db, prefs, platform, key), None)
    if not item:
        raise DraftConflict("原稿已变化或不属于当前账号，请重新选择")
    return item[1]


def _site(address):
    if not isinstance(address, str):
        return ""
    try:
        url = urlsplit(address)
        return (url.hostname or "") if url.scheme in ("https", "http") else ""
    except ValueError:
        return ""


def source(db, policy, key, signature=None):
    if not isinstance(key, str) or not key:
        raise ValueError("请选择资料")
    item, current = document(db, policy, key)
    if signature is not None and signature != current:
        raise ValueError("引用资料已变化或不可用，请重新选择")
    return {"id": key, "signature": current, "title": str(item.get("title") or "未命名资料")[:100],
            "text": item["text"][:1600], "shortened": len(item["text"]) > 1600,
            "day": str(item.get("day") or "")[:10], "published_at": str(item.get("published_at") or "")[:32],
            "site": _site(item.get("url"))}


def catalog(db, current, platform, policy):
    works = [{"id": key, "title": row["title"], "excerpt": row["body"][:72], "revision": fingerprint(row),
              "scene": (row.get("writing_skill") or {}).get("scene", "自动判断")}
             for key, row in articles(db, current, platform)]
    sources = []
    for row in db.execute("SELECT id FROM objects WHERE kind='source' ORDER BY rowid DESC LIMIT 100"):
        try:
            item = source(db, policy, row[0])
        except ValueError:
            continue
        sources.append({k: item[k] for k in ("id", "title", "signature")})
    return {"works": works, "sources": sources}


def link(db, policy, ids):
    links = {}
    for key in ids:
        links[key] = source(db, policy, key)["signature"]
    return links


def validate(db, policy, current, platform, item):
    from . import creative

    topic = item.get("creative_topic")
    creative.check_reference(db, current, topic)
    if item.get("article"):
        value = read_article(db, current, platform, item["article"])
        if fingerprint(value) != item["revision"] or creative.snapshot(value.get("selected_topic") or {}) != topic:
            raise DraftConflict("训练所用的原稿已变更，请重新导入")
        if value.get("analysis_context"):
            analysis_publication.check(db, {"kind": "publish", "content": value, "human_review": True}, policy)
    rows = [source(db, policy, key, signature) for key, signature in item["links"].items()]
    for row in rows:
        creative.label(topic, row, "text")
    return rows


def reviewed(db, data, current, policy, platform):
    """Recheck support without removing historical exercises from the workbook."""
    eligible = []
    unavailable = []
    for item in data["sessions"]:
        versions = [row for row in item["versions"] if row.get("review") or row.get("reference")]
        if not versions:
            continue
        try:
            validate(db, policy, current, platform, item)
        except ValueError:
            unavailable.append(versions[-1]["id"])
        else:
            eligible.append(item)
    return {**data, "sessions": eligible}, sorted(unavailable)


def prior_titles(db, data, current, policy, platform):
    # Even a title supplied only to avoid repetition can contain source facts.
    titles = []
    for item in sorted(data["sessions"], key=lambda row: row["updated"], reverse=True)[:20]:
        try:
            validate(db, policy, current, platform, item)
        except ValueError:
            continue
        titles.append(item["versions"][0]["title"])
    return list(dict.fromkeys(titles))


def parent(db, current, platform, item):
    if not item.get("article"):
        return {"id": None}
    data = evidence(read_article(db, current, platform, item["article"]))
    # A training rewrite cannot inherit a declaration that it is human-authored.
    data.pop("authorship", None)
    return {**data, "id": item["article"]}


def family(title, body):
    return identity(re.sub(r"\s+", "", title+body))


def references(db, data, current, policy, platform):
    from .library import samples

    result = samples(db, current)
    counts = {}
    for item in sorted(data["sessions"], key=lambda s: s["updated"], reverse=True):
        for version in reversed(item["versions"]):
            scene = item["scene"]
            if not version.get("reference") or counts.get(scene, 0) >= 2:
                continue
            try:
                validate(db, policy, current, platform, item)
            except ValueError:
                continue
            if item.get("article"):
                result.append({"scene": item["scene"], "length": len(version["body"])})
            else:
                result.append({"scene": item["scene"], "title": version["title"], "body": version["body"][:220]})
            counts[scene] = counts.get(scene, 0) + 1
    return result


def writing_examples(db, current, policy, platform):
    from .memory import key

    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='writing_training' "
                     "AND json_extract(data,'$.has_references')=1", (key(current['key']),)).fetchone()
    from .creative import unpack
    return references(db, unpack(json.loads(row[0])) if row else {"sessions": []}, current, policy, platform)

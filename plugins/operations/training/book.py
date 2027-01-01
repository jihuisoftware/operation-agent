"""A private workbook per writing preference binding, never a draft or a publication."""
from collections import Counter
import json
import time
import uuid

from .. import article_scores, writing_preferences as prefs, writing_samples, writing_style
from ..business_run import active
from ..operator_memory import identity
from ..policy import now_iso
from ..store import encoded
from ..writing_drafts import DraftConflict
from . import creative, memory, materials, transfer


def uid():
    return uuid.uuid4().hex


def empty():
    return dict(revision=0, sessions=[], manual=[], decisions={}, paused=False, requests={}, days=30)


def load(store, db, platform, version, policy, body=None):
    current, names, stamp = prefs.checked(store, db, platform, version, policy)
    key = memory.key(current["key"])
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='writing_training'", (key,)).fetchone()
    data = creative.unpack(json.loads(row[0])) if row else empty()
    business, topic, _, account, site = prefs.binding(store, db, policy, platform)
    data["portable"] = identity(business, topic, account, site)
    data["platform"] = platform
    if not row:
        transfer.restore(db, data)
    if body is not None:
        if not active(store, db):
            raise ValueError("当前业务不可操作")
        if body.get("stamp") != identity(stamp, data["revision"]) or body.get("scope") != current["key"]:
            raise DraftConflict("训练记录、账号或计划已变化，请刷新后再试")
    return data, current, names, stamp


def save(db, data, current):
    if data.get("web_picks"):
        keep = {v["id"] for item in data["sessions"] for v in item["versions"]}
        data["web_picks"] = {key:v for key,v in data["web_picks"].items() if key in keep}
    data["revision"] += 1
    data["active_rules"] = [{k: row[k] for k in ("scene", "state", "text")} for row in memory.compiled(data)
                            if row["state"] in ("明确要求", "已确认", "稳定")]
    data["has_references"] = any(v.get("reference") for s in data["sessions"] for v in s["versions"])
    db.execute("DELETE FROM objects WHERE kind='training_archive' AND id=?",
               ("training-archive:" + data["portable"],))
    db.execute("INSERT INTO objects VALUES (?,'writing_training',?,?) ON CONFLICT(id) DO UPDATE SET "
               "data=excluded.data,created=excluded.created WHERE kind='writing_training'",
               (memory.key(current["key"]), encoded(creative.pack(data)), now_iso()))


def locate(data, key):
    for item in data["sessions"]:
        for row in item["versions"]:
            if row["id"] == key:
                return item, row
    raise DraftConflict("未找到对应的训练版本，请刷新")


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"请填写完整内容，最多 {limit} 字")
    return value.strip()


def create(data, seed, scene, links, mode="自由试写", **extra):
    if scene not in (writing_style.AUTO, *writing_style.SCENES):
        raise ValueError("写作场景无效")
    item = dict(id=uid(), seed=seed, scene=scene, links=links, mode=mode, versions=[], **extra)
    item.setdefault("family", identity(seed, sorted(links)))
    data["sessions"].insert(0, item)
    return item


def append(item, title, body, kind, parent="", **extra):
    row = dict(id=uid(), title=text(title, 200), body=text(body, 10000), kind=kind, parent=parent,
               at=now_iso(), **extra)
    item["versions"].append(row)
    item["updated"] = time.time()
    return row


def import_article(db, data, current, policy, body):
    platform = body["platform"]
    key = body["article"]
    old = materials.read_article(db, current, platform, key)
    if materials.fingerprint(old) != body["content_revision"]:
        raise DraftConflict("原文章已更新，请刷新后再导入")
    existing = next((s for s in data["sessions"] if s.get("article") == key and
                     s.get("revision") == body["content_revision"]), None)
    topic = creative.snapshot(old.get("selected_topic") or {})
    if existing:
        if topic:
            existing.update(creative_topic=topic, scene=topic["creative_brief"]["scene"])
        materials.validate(db, policy, current, platform, existing)
        return existing["versions"][-1]["id"]
    scene = (old.get("writing_skill") or {}).get("scene") or writing_style.infer(old["title"])
    links = materials.link(db, policy, old.get("source_ids", []))
    item = create(data, old["title"], scene, links, "已有文章", article=key, revision=body["content_revision"],
                  family=old.get("revision_root_id") or key, assets=old.get("asset_ids", []))
    if topic:
        item["creative_topic"] = topic
        item["scene"] = topic["creative_brief"]["scene"]
    materials.validate(db, policy, current, platform, item)
    return append(item, old["title"], old["body"], "原稿")["id"]


def correction(row, body):
    mark = article_scores.validate(body)
    dims = body.get("dimensions", {})
    if not isinstance(dims, dict) or any(k not in memory.DIMENSIONS or type(v) is not int or not 1 <= v <= 5
                                        for k, v in dims.items()):
        raise ValueError("分项评分无效")
    scope = body.get("range", "当前平台")
    if scope not in memory.SCOPES:
        raise ValueError("请选择本次批改的适用范围")
    explicit = body.get("explicit", False)
    if type(explicit) is not bool or explicit and scope == "本篇":
        raise ValueError("本篇的意见不能同时设为长期要求")
    if explicit:
        memory.instruction(mark["note"])
    notes = body.get("annotations", [])
    if not isinstance(notes, list) or len(notes) > 24:
        raise ValueError("每版最多保留 24 条批注")
    return {**mark, "explicit": explicit, "dimensions": dims, "scope": scope, "at": time.time(), "learned": False,
            "annotations": [annotation(row, note) for note in notes]}


def annotation(row, note):
    if not isinstance(note, dict) or note.get("field") not in ("title", "body"):
        raise ValueError("批注位置无效")
    raw = row[note["field"]]
    start, end = note["start"], note["end"]
    if type(start) is not int or type(end) is not int or not (0 <= start < end <= len(raw)):
        raise ValueError("批注范围无效")
    if raw[start:end] != note["quote"]:
        raise DraftConflict("原句已变化，请重新选择文字")
    return dict(field=note["field"], start=start, end=end, quote=raw[start:end], note=memory.clean(note["note"]))


def manual(db, data, current, policy, body):
    action = body["action"]
    if action == "import":
        return import_article(db, data, current, policy, body)
    if action == "rule":
        eligible = None
        if body["decision"] in ("on", "off", "removed"):
            eligible, _ = materials.reviewed(db, data, current, policy, body["platform"])
        memory.manage(data, body, eligible=eligible)
        return body.get("version_id", "")
    if action == "retain":
        if body["days"] not in (7, 30, 90, 0):
            raise ValueError("保留时长无效")
        data["days"] = body["days"]
        return body.get("version_id", "")
    if action == "paste":
        title, raw = text(body["title"], 200), text(body["body"], 10000)
        item = create(data, title, body["scene"], {}, "我的范文", family=writing_samples.body_key(raw))
        return append(item, title, raw, "录入")["id"]
    item, row = locate(data, body["version_id"])
    if action == "edit":
        if (row["title"], row["body"]) == (text(body["title"], 200), text(body["body"], 10000)):
            raise ValueError("文字没有变化")
        return append(item, body["title"], body["body"], "手改", row["id"])["id"]
    if action == "delete":
        if body.get("confirm") is not True:
            raise ValueError("请先确认删除训练")
        data["sessions"].remove(item)
        return ""
    if action == "best":
        item["best"] = row["id"] if item.get("best") != row["id"] else None
    elif action == "withdraw":
        row.pop("review", None)
        row.pop("error", None)
    elif action in ("favorite", "reference"):
        row[action] = not row.get(action)
    else:
        raise ValueError("无效的训练操作")
    item["updated"] = time.time()
    return row["id"]


def expire(data):
    if not data["days"]:
        return False
    since = time.time() - data["days"] * 86400
    before = len(data["sessions"])
    data["sessions"] = [s for s in data["sessions"] if s["updated"] >= since or
                        any(v.get("favorite") or v.get("reference") or v.get("review") or v.get("handoff")
                            for v in s["versions"])]
    return before != len(data["sessions"])


def stats(data):
    rows = [v for s in data["sessions"] for v in s["versions"]]
    reviews = sorted([v["review"] for v in rows if v.get("review")], key=lambda r: -r["at"])
    scores = [r["score"] for r in reviews]
    firsts = [s["versions"][0] for s in data["sessions"]]
    first = [v["review"]["score"] for v in firsts if v.get("review") and v["kind"] == "AI"]
    problems = Counter(t for v in rows for t in (v.get("review") or {}).get("tags", []) if t in article_scores.CHANGE)
    updates = [sum(1 for v in s["versions"] if v["parent"]) for s in data["sessions"] if s["versions"][0].get("review")]
    return {"count": len(scores), "versions": len(rows), "first_count": len(first),
            "recent": round(sum(scores[:10])/len(scores[:10]), 1) if scores else None,
            "changes": round(sum(updates)/len(updates), 1) if updates else None,
            "tokens": data.get("tokens", 0), "unknown": data.get("unknown", 0),
            "first": round(sum(first)/len(first), 1) if first else None,
            "satisfied": round(100*sum(n >= 4 for n in first)/len(first)) if first else None,
            "average": round(sum(scores)/len(scores), 1) if scores else None,
            "problems": [f"{article_scores.CHANGE[k]} × {n}" for k, n in problems.most_common(5)]}


def catalog(store, platform, selected="", message="", *, selection=None, proposal=None):
    from ..topics import catalog as topics
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data, current, names, stamp = load(store, db, platform, version, policy)
        from . import selections
        chosen = selections.prepare(store, db, policy, version, selection, proposal) if selection is not None else []
        enabled = active(store, db)
        if enabled and expire(data):
            save(db, data, current)
        eligible, unavailable = materials.reviewed(db, data, current, policy, platform)
        options = materials.catalog(db, current, platform, policy)
        from . import images, library
        options.update(images.catalog(db, current["key"], platform, data["sessions"]))
        options["library"] = library.catalog(db, current, policy, platform)
        if platform == "xiaohongshu" and current.get("creation", {}).get("mode", "legacy") != "legacy":
            options["creative_edits"] = current.get("creative_edits", [])
        if platform.startswith("manual-"):
            from . import web_candidates
            options["website"] = web_candidates.status(store, db, data, current, policy, version)
        if chosen:
            selections.include(options, chosen)
        if proposal is not None:
            from . import proposals
            options["proposal"] = proposals.prepare(store, db, policy, version, proposal, chosen, platform)
    available = {item["id"] for item in options["sources"]}
    available_topics = [dict(title=t["title"], sources=t["source_ids"]) for t in topics(store)["candidates"]
                        if not t.get("creative_brief") and set(t["source_ids"]) <= available]
    return {**options, "topics": available_topics, "platform": platform, "platforms": names, "scope": current["key"],
            "topic": policy["topic"], "active": enabled, "stamp": identity(stamp, data["revision"]),
            "scenes": [writing_style.AUTO, *writing_style.SCENES], "dimensions": memory.DIMENSIONS,
            "tags": article_scores.OPTIONS, "rules": [{**rule, "basis": identity(rule)} for rule in memory.compiled(eligible)],
            "paused": data["paused"], "unavailable_reviews": unavailable,
            "sessions": [creative.display(item) for item in sorted(data["sessions"], key=lambda s: s["updated"], reverse=True)],
            "selected": selected, "notice": message, "can_undo": bool(data.get("undo")), "stats": stats(data), "days": data["days"]}

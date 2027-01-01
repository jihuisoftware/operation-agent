"""Private style samples. Only an explicit training copy creates a session."""
import json
import re
import unicodedata

from .. import writing_preferences as prefs, writing_samples, writing_style
from ..operator_memory import identity
from ..policy import now_iso
from ..store import encoded
from ..writing_drafts import DraftConflict
from . import book, materials

ACTIONS = {"library_add", "library_remove", "library_toggle", "library_train", "library_remove_work"}


def prefix(current):
    return "training-example:" + current["key"] + ":"


def work_rows(db, current, policy, platform):
    if not any(m["rating"] == "reference" for m in current.get("feedback", {}).values()):
        return {}
    articles = writing_samples.usable(writing_style.article_rows(db, current, policy, platform))
    return {key: articles[key] for key, mark in writing_style.ratings(current, articles).items()
            if mark["rating"] == "reference"}


def catalog(db, current, policy, platform):
    rows = db.execute("""
        SELECT id, created, json_extract(data,'$.title') AS title,
               json_extract(data,'$.scene') AS scene, json_extract(data,'$.enabled') AS enabled,
               length(json_extract(data,'$.body')) AS size, substr(json_extract(data,'$.body'),1,72) AS excerpt
        FROM objects WHERE kind='training_example' AND id GLOB ? ORDER BY rowid DESC
    """, (prefix(current) + "*",))
    imported = [{**dict(row), "kind": "file", "enabled": bool(row["enabled"])} for row in rows]
    original = [dict(id=key, kind="work", enabled=True, scene=row["scene"], title=row["title"],
                     size=row["length"], revision=row["revision"], structure_only=row["structure_only"])
                for key, row in work_rows(db, current, policy, platform).items()]
    return imported + original


def samples(db, current):
    # Two per scene suffice even when the planner changes the scene after reading the brief.
    return [dict(title=row[0], scene=row[1], body=row[2]) for row in db.execute("""
        SELECT title,scene,opening FROM (
          SELECT json_extract(data,'$.title') AS title, json_extract(data,'$.scene') AS scene,
                 substr(json_extract(data,'$.body'),1,220) AS opening, rowid AS position,
                 row_number() OVER (PARTITION BY json_extract(data,'$.scene') ORDER BY rowid DESC) AS rank
          FROM objects WHERE kind='training_example' AND id GLOB ? AND json_extract(data,'$.enabled')=1
        ) WHERE rank<=2 ORDER BY position DESC
    """, (prefix(current) + "*",))]


def read(db, current, key):
    if isinstance(key, str) and key.startswith(prefix(current)):
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='training_example'", (key,)).fetchone()
        if row:
            return json.loads(row[0])
    raise DraftConflict("范文已移除或当前账号不匹配，请刷新")


def detail(store, body):
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        _, current, _, _ = book.load(store, db, body["platform"], version, policy, body)
        key = body["example_id"]
        if body.get("kind") == "work":
            row = work_rows(db, current, policy, body["platform"]).get(key)
            if not row or row["revision"] != body.get("revision"):
                raise DraftConflict("范文原稿已变化，请刷新")
            value = materials.read_article(db, current, body["platform"], key)
            return {"title": value["title"], "body": value["body"]}
        value = read(db, current, key)
        return {field: value[field] for field in ("title", "body", "scene", "enabled")}


def add(db, current, body):
    entries = body["entries"]
    enabled = body.get("enabled", True)
    if not isinstance(entries, list) or not 1 <= len(entries) <= 20 or type(enabled) is not bool:
        raise ValueError("请一次添加 1 至 20 篇范文")
    count = 0
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("scene") not in (writing_style.AUTO, *writing_style.SCENES):
            raise ValueError("请选择有效的写作场景")
        title = book.text(entry.get("title"), 200)
        text = book.text(entry.get("body"), 10000)
        if "\x00" in title + text:
            raise ValueError("请提供可读的文章文本")
        normalized = re.sub(r"\s+", "", unicodedata.normalize("NFC", text))
        key = prefix(current) + identity(normalized)
        value = dict(title=title, body=text, scene=entry["scene"], enabled=enabled)
        count += db.execute("INSERT OR IGNORE INTO objects VALUES (?,'training_example',?,?)",
                            (key, encoded(value), now_iso())).rowcount
    duplicate = len(entries) - count
    return f"已加入 {count} 篇范文" + (f"，跳过 {duplicate} 篇重复文章" if duplicate else "")


def change(db, data, current, policy, body):
    selected = body.get("version_id", "")
    action = body["action"]
    if action == "library_add":
        return selected, add(db, current, body)
    key = body["example_id"]
    if action == "library_remove_work":
        rows = writing_style.article_rows(db, current, policy, body["platform"])
        row = rows.get(key)
        if (not row or row["revision"] != body.get("revision")
                or writing_style.ratings(current, rows).get(key, {}).get("rating") != "reference"):
            raise DraftConflict("范文原稿已变化，请刷新")
        writing_style.rate(current, dict(article=key, text_key=row["text_key"], rating="remove"), rows)
        prefs.persist(db, current)
        return selected, "已取消范文标记，原稿未改动"
    value = read(db, current, key)
    if action == "library_remove":
        db.execute("DELETE FROM objects WHERE id=? AND kind='training_example'", (key,))
        return selected, "已移除范文"
    if action == "library_toggle":
        value["enabled"] = not value["enabled"]
        db.execute("UPDATE objects SET data=? WHERE id=? AND kind='training_example'", (encoded(value), key))
        return selected, "已开启写作参考" if value["enabled"] else "已暂停写作参考"
    item = book.create(data, value["title"], value["scene"], {}, "范文练习",
                       family=materials.family(value["title"], value["body"]))
    version = book.append(item, value["title"], value["body"], "范文副本")
    return version["id"], "已创建独立训练副本"

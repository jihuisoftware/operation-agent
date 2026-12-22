"""Immutable, topic-local web search steps. Restoring steps never restores a grant."""
import json
import re
import time
import uuid

from . import search_lesson_quality as quality

SCHEMA = """
CREATE TABLE IF NOT EXISTS search_lesson_versions(
    topic TEXT NOT NULL, account TEXT NOT NULL, site TEXT NOT NULL, version INTEGER NOT NULL,
    snapshot TEXT NOT NULL, PRIMARY KEY(topic,account,site,version),
    FOREIGN KEY(topic,account,site) REFERENCES search_lessons(topic,account,site) ON DELETE CASCADE);
"""
REASONS = ("layout", "target", "ambiguous", "method")
LOCALES = ("zh", "zh-CN", "zh-TW", "zh-Hans", "zh-Hant", "ja", "ja-JP", "ko", "ko-KR",
           "en", "en-US", "en-GB", "fr", "de", "es", "pt", "pt-BR", "it")
# Only complete, literal paths are accepted. Never normalize an arbitrary prefix
# from a page or template into a trusted destination.
PUBLIC_SITE = r"(?:community|forum|blog|library|resources|help-center|knowledge-base)"
PUBLIC_COLLECTION = r"(?:articles|posts|notes|stories|docs|guides|topics|questions|discussions|tutorials)"
_NAMESPACE = rf"(?:{PUBLIC_SITE}(?:/{PUBLIC_COLLECTION})?|{PUBLIC_COLLECTION})"
_SEARCH = r"(?:search|search/|find|search/results)"
_HOME_SEARCH = {"/", *(f"/{locale}/" for locale in LOCALES)}
_SEARCH_PATH = re.compile(r"/(?:(?:" + "|".join(map(re.escape, LOCALES)) + r")/)?"
                          + rf"(?:{_SEARCH}|s|results|{_NAMESPACE}/{_SEARCH})")
SEARCH_LAYOUTS = {
    prefix + shape
    for prefix in ("", "region-", "heading-", "articles-", "posts-", "notes-")
    for shape in ("article", "list")
}


def validate_entry(entry):
    if (not isinstance(entry, dict) or entry.keys() != {"path", "parameter"}
            or not isinstance(entry["path"], str)
            or not (_SEARCH_PATH.fullmatch(entry["path"]) or
                    (entry["path"] in _HOME_SEARCH and entry["parameter"] == "s"))
            or entry["parameter"] not in ("q", "query", "keyword", "search", "kw", "s")):
        raise ValueError("仅支持单参数公开搜索入口")
    return entry


def validate_rule(rule):
    if (not isinstance(rule, dict) or rule.keys() != {"path", "parameter", "layout"}
            or not isinstance(rule["layout"], str) or rule["layout"] not in SEARCH_LAYOUTS):
        raise ValueError("仅支持已示范的单参数公开搜索页和明确的结果列表")
    validate_entry({"path": rule["path"], "parameter": rule["parameter"]})
    if rule["path"] in _HOME_SEARCH and rule["layout"] in ("article", "list"):
        raise ValueError("首页搜索需要明确标注的搜索结果区")
    return rule


def public(lesson):
    """Project explicitly so trial digests, leases and prior inputs stay private."""
    rule = lesson.get("suspended") or lesson.get("rule")
    if not rule:
        return {"passes": 0, "rule": None}
    view = {"rule": validate_rule(rule), "version": lesson.get("version", 1), "passes": lesson["passes"]}
    for name in ("verified_at", "restored_from", "blocked", "paused"):
        if name in lesson:
            view[name] = lesson[name]
    return view


def _snapshot(lesson):
    return {**public(lesson), **quality.project(lesson)}


def history(db, key):
    return [_snapshot(json.loads(row[0])) for row in db.execute(
        """SELECT snapshot FROM directory.search_lesson_versions
           WHERE topic=? AND account=? AND site=? ORDER BY version DESC""", key)]


def forget(db, key):
    db.execute("DELETE FROM directory.search_lesson_versions WHERE topic=? AND account=? AND site=?", key)


def suspend(lesson, reason):
    if reason not in REASONS:
        raise ValueError("无法确认页面变化类型")
    # Older backends also require 'rule' to begin a search. Leave it absent
    # while quarantined, even if this was a previously verified version.
    lesson["suspended"] = lesson.pop("rule")
    lesson.pop("recent", None)
    lesson["blocked"] = reason
    for field in ("word", "results", "salt"):
        lesson.pop(field, None)


def _prior(db, key, version):
    if type(version) is not int or not 0 < version < 2**63:
        raise ValueError("请选择可回退的版本")
    row = db.execute("""SELECT snapshot FROM directory.search_lesson_versions
                        WHERE topic=? AND account=? AND site=? AND version=?""", (*key, version)).fetchone()
    if not row or (prior := public(json.loads(row[0])))["passes"] != 2:
        raise ValueError("仅可选择本主题与网站已验证过的历史版本")
    return prior["rule"]


def require_idle(db, key, lesson):
    pending = lesson.get("pending")
    if pending and db.execute("""SELECT 1 FROM directory.account_leases
            WHERE topic_id=? AND account_id=? AND command_id=? AND expires>?""",
                              (key[0], key[1], pending["id"], time.time())).fetchone():
        raise ValueError("请等待当前搜索结束或暂停后再修改规则")
    quality.complete(lesson, "unknown")


def revise(db, key, body, lesson):
    require_idle(db, key, lesson)
    previous = _snapshot(lesson)
    if not previous["rule"]:
        raise ValueError("请先示范搜索")
    if body["action"] == "restore":
        candidate = _prior(db, key, body["version"])
    else:
        candidate = validate_rule(body["rule"])
    db.execute("INSERT INTO directory.search_lesson_versions VALUES (?,?,?,?,?)",
               (*key, previous["version"], json.dumps(previous)))
    lesson.clear()
    lesson.update(version=previous["version"] + 1, rule=candidate, passes=0, salt=uuid.uuid4().hex)
    if body["action"] == "restore":
        lesson["restored_from"] = body["version"]


def catalog_item(site, data, topic, lease, revision):
    lesson = json.loads(data)
    view = public(lesson)
    rule = view.pop("rule")
    if not rule:
        return None
    if article := lesson.get("article"):
        view["article"] = {key: article[key] for key in ("version", "passes", "blocked") if key in article}
    template = {"schema": 1, "intent": "content.search", "surface": "web", "rule": rule}
    return {"site": site, "revision": revision, "template": template, **view, **quality.project(lesson, topic=topic, lease=lease)}

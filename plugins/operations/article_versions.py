"""Archived article layouts belong to the parent search and never contain grants or sample IDs."""

# An older desktop can still teach or delete a layout after rollback. Keep these
# transitions atomic with its updates, without persisting the full lesson JSON.
SCHEMA = """
CREATE TABLE IF NOT EXISTS article_lesson_versions(
    topic TEXT NOT NULL, account TEXT NOT NULL, site TEXT NOT NULL, version INTEGER NOT NULL,
    route TEXT NOT NULL, layout TEXT NOT NULL, passes INTEGER NOT NULL,
    blocked INTEGER NOT NULL, verified_at TEXT, restored_from INTEGER,
    PRIMARY KEY(topic,account,site,version),
    FOREIGN KEY(topic,account,site) REFERENCES search_lessons(topic,account,site) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS article_archive AFTER UPDATE OF data ON search_lessons
WHEN json_extract(NEW.data,'$.article.version') > json_extract(OLD.data,'$.article.version')
BEGIN
    INSERT INTO article_lesson_versions VALUES (
        OLD.topic,OLD.account,OLD.site,json_extract(OLD.data,'$.article.version'),
        json_extract(OLD.data,'$.article.rule.route'),json_extract(OLD.data,'$.article.rule.layout'),
        json_extract(OLD.data,'$.article.passes'),coalesce(json_extract(OLD.data,'$.article.blocked'),0),
        json_extract(OLD.data,'$.article.verified_at'),json_extract(OLD.data,'$.article.restored_from'));
END;
CREATE TRIGGER IF NOT EXISTS article_history_remove AFTER UPDATE OF data ON search_lessons
WHEN json_type(OLD.data,'$.article')='object' AND json_type(NEW.data,'$.article') IS NULL
BEGIN
    DELETE FROM article_lesson_versions WHERE topic=OLD.topic AND account=OLD.account AND site=OLD.site;
END;
"""

_SELECT = "SELECT * FROM directory.article_lesson_versions WHERE topic=? AND account=? AND site=?"


def _rule(row):
    from .article_lessons import LAYOUTS, PATH

    if row["layout"] not in LAYOUTS or not PATH.fullmatch("/" + row["route"] + "/sample"):
        raise ValueError("历史正文步骤包含不支持的路径或版式，请重新示范")
    return {"route": row["route"], "layout": row["layout"]}


def history(db, key):
    result = []
    for row in db.execute(_SELECT + " ORDER BY version DESC", key):
        item = {"rule": _rule(row), "version": row["version"], "passes": row["passes"],
                "blocked": bool(row["blocked"])}
        for field in ("verified_at", "restored_from"):
            if row[field] is not None:
                item[field] = row[field]
        result.append(item)
    return result


def prior(db, key, version):
    if type(version) is not int or not 0 < version < 2**63:
        raise ValueError("请选择历史正文版本")
    row = db.execute(_SELECT + " AND version=? AND passes=2", (*key, version)).fetchone()
    if not row:
        raise ValueError("仅可回退到已完成两次试跑的历史正文版本")
    return _rule(row)

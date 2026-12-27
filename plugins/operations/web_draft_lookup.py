"""Local title lookup for an already verified editor, without a new review or write grant."""
import json
import re

from . import web_draft_transfer
from .lesson_privacy import sensitive

SIZE = 10
MAX_CURSOR = 2**53 - 1
PREFIX = "draft."


def _eligible():
    from .content_library import FILTERS, JOIN

    # Match public_draft_rows so SQLite can stream backwards without sorting
    # all manuscript bodies. Projection still enforces every privacy check.
    return ("SELECT c.rowid,c.id,c.data,r.data,c.created " + JOIN +
            " AND coalesce(json_extract(c.data,'$.visibility'),'public')='public' AND " + FILTERS["drafts"])


def _project(db, row, target, review):
    from .web_automation import digest

    cursor, key, raw, release, created = row
    draft = json.loads(raw)
    # A cursor locates a row. Rebind the full current manuscript and release
    # to the held page each time, including immediately before consuming consent.
    option = f"{PREFIX}{cursor}." + digest([review, cursor, key, draft, release, created])
    return web_draft_transfer.projection(db, target, draft, option)


def page(db, topic, target, body):
    query, before = body["query"], body["before"]
    if (not isinstance(query, str) or len(query) > 200 or not query.isprintable() or sensitive(query, keyword=True)
            or type(before) is not int or not 0 <= before <= MAX_CURSOR):
        raise ValueError("请输入普通标题文字并核对草稿页码")
    sql = _eligible() + " AND c.rowid<=? AND instr(lower(json_extract(c.data,'$.title')),lower(?)) ORDER BY c.rowid DESC"
    rows = db.execute(sql, (before - 1 if before else MAX_CURSOR, query.strip()))
    results, last = [], None
    for row in rows:
        item = _project(db, row, target, body["review"])
        if not item:
            continue
        if len(results) == SIZE:
            return {"drafts": results, "next_before": last}
        results.append(dict(web_draft_transfer.summary(db, topic, item), stored_at=row[4]))
        last = row[0]
    return {"drafts": results, "next_before": None}


def selected(db, target, body):
    match = re.fullmatch(r"draft\.([1-9][0-9]{0,15})\.[0-9a-f]{64}", body["option"])
    if not match:
        return
    row = db.execute(_eligible() + " AND c.rowid=?", (int(match[1]),)).fetchone()
    if row and (item := _project(db, row, target, body["review"])):
        yield item

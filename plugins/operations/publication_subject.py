"""One account and publication identity for feedback and operator-entered metrics."""

import json

from .business_run import active
from .content_release import fingerprint
from .operator_memory import identity
from .publication_status import complete


def _account(store, db):
    if not store.workspace or getattr(store, "debug_id", None) or not active(store, db):
        return None
    row = db.execute("""
        SELECT a.identity FROM directory.businesses b
        JOIN directory.accounts a ON a.id=b.account
        JOIN directory.account_logins l ON l.account_id=a.id AND l.platform='xiaohongshu'
        WHERE b.id=? AND a.id=? AND a.identity!='' AND coalesce(a.conflict,'')=''
        AND json_extract(l.record,'$.state')='logged_in'
        AND json_extract(l.record,'$.account_id')=a.identity
        AND coalesce((SELECT json_extract(data,'$.account_id') FROM settings WHERE id=1),'') IN ('',a.identity)
    """, (store.scope["business_id"], store.scope["account"])).fetchone()
    return row[0] if row else None


def _project(store, row, account):
    action = json.loads(row["data"])
    result = json.loads(row["result"])
    content = action.get("content") or {}
    article = content.get("id")
    if not isinstance(article, str) or not article:
        return None
    title = content.get("title")
    if (action.get("account_id") != account or action.get("platform", "xiaohongshu") != "xiaohongshu"
            or action.get("debug_id") or content.get("debug_id") or content.get("analysis_context")
            or content.get("visibility", "public") != "public" or result.get("verification_stale")
            or not complete({"state": row["state"], "result": result})
            or not isinstance(title, str) or not title.strip()):
        return None
    scope = store.scope
    edition = fingerprint(content)
    key = identity(scope["business_id"], scope["id"], scope["account"], account, row["id"], article,
                   result.get("note_id"), edition)
    origin = {"business_id": scope["business_id"], "topic_id": scope["id"], "action_id": row["id"]}
    return {"key": key, "day": row["day"], "title": title[:200], "article": article, "origin": origin,
            "account": account, "note_id": result.get("note_id"), "created": row["created"], "content_revision": edition}


def verified(store, db, row):
    if not row or row["state"] not in ("published", "confirmed"):
        return None
    account = _account(store, db)
    return _project(store, row, account) if account else None


def _distinct(store, rows, account):
    seen = set()
    result = []
    for row in rows:
        if row["manuscript"] in seen:
            continue
        seen.add(row["manuscript"])
        if post := _project(store, row, account):
            result.append(post)
    return result


def recent(store, db):
    account = _account(store, db)
    if not account:
        return []
    # Keep the topic agent's publication history window, independent of the
    # weekly business review which needs every eligible post in its own period.
    rows = db.execute("""SELECT id,day,created,data,state,result,json_extract(data,'$.content.id') AS manuscript
                        FROM actions WHERE kind='publish' AND state IN ('published','confirmed')
                        ORDER BY created DESC,rowid DESC LIMIT 15""")
    return _distinct(store, rows, account)


def in_period(store, db, start, end):
    account = _account(store, db)
    if not account:
        return None
    rows = db.execute("""SELECT id,day,created,data,state,result,json_extract(data,'$.content.id') AS manuscript
                        FROM actions WHERE kind='publish' AND state IN ('published','confirmed')
                        AND day BETWEEN ? AND ? AND json_extract(data,'$.account_id')=?
                        ORDER BY created DESC,rowid DESC""", (start, end, account))
    return _distinct(store, rows, account)

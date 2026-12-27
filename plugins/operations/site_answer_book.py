"""Private per-site answer management, even after the original comment has been closed."""

import json
from uuid import uuid4

from . import messages, site_answers
from .policy import stored_policy
from .web_automation import digest

SIZE = 15


def _receipt(store, book, stamp, revision):
    return digest(
        ["withdraw-site-answer", str(store.workspace.root), store.scope["business_id"], book, stamp, revision]
    )


def _item(store, book, stamp, day, row):
    text = row["original"] or ""
    return dict(
        question=text if site_answers.question(text) == row["question"] else "",
        text=row["answer"],
        revision=row["revision"],
        saved=row["saved"],
        uses=row["uses"],
        edited=row["edited"],
        valid_until=row["valid_until"],
        expired=site_answers.expired(row, day),
        withdraw=_receipt(store, book, stamp, row["revision"]),
    )


def catalog(store, platform, page):
    if page < 1:
        raise ValueError("请选择有效页码")
    with store.connection() as db:
        db.execute("BEGIN")
        book, actor, stamp = site_answers.account(store, db, platform)
        policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
        day = site_answers.local_day(policy)
        source = " FROM directory.site_answers WHERE " + site_answers.SCOPE + " AND answer IS NOT NULL"
        total = db.execute("SELECT count(*)" + source, book).fetchone()[0]
        pages = max(1, (total + SIZE - 1) // SIZE)
        page = min(page, pages)
        items = []
        # The inbox is created lazily. Join just this page, after filtering by
        # topic, registered site and principal. Do not duplicate comment text.
        if total:
            rows = db.execute(
                f"""WITH recent AS (SELECT *, rowid AS position {source}
                    ORDER BY saved DESC,rowid DESC LIMIT ? OFFSET ?)
                    SELECT a.*,json_extract(m.item,'$.text') AS original,
                           count(u.receipt) AS uses, coalesce(sum(u.edited),0) AS edited FROM recent a
                    LEFT JOIN directory.inbound_messages m ON m.id=a.source AND m.topic=a.topic
                      AND m.slot=a.slot AND m.account=? AND m.kind=a.site||':reply'
                    LEFT JOIN directory.site_answer_uses u ON u.revision=a.revision
                    GROUP BY a.revision
                    ORDER BY a.saved DESC,a.position DESC""",
                (*book, SIZE, (page - 1) * SIZE, actor),
            )
            items = [_item(store, book, stamp, day, row) for row in rows]
    return dict(page=page, pages=pages, total=total, items=items, account=actor)


def withdraw(store, body):
    if (
        set(body) != {"platform", "revision", "withdraw", "confirmed"}
        or body["confirmed"] is not True
        or not isinstance(body["revision"], str)
    ):
        raise ValueError("请确认要撤回的本站答复")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        book, _, stamp = site_answers.account(store, db, body["platform"])
        if body["withdraw"] != _receipt(store, book, stamp, body["revision"]):
            raise messages.Conflict(site_answers.STALE)
        result = db.execute(
            f"""UPDATE directory.site_answers
            SET revision=?,source=NULL,answer=NULL,saved=NULL,valid_until=NULL
            WHERE {site_answers.SCOPE} AND revision=? AND answer IS NOT NULL""",
            (uuid4().hex, *book, body["revision"]),
        )
        if not result.rowcount:
            raise messages.Conflict(site_answers.STALE)
    return {"ok": True}

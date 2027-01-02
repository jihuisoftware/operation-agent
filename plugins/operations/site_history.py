"""Paged, topic-local distribution status. Do not load or return full manuscripts for list views."""

import json

from .business_run import active
from .site_publications import KIND, _public, progress
from .web_control import scope_account

GROUP = {
    "scheduled": "pending",
    "queued": "pending",
    "running": "pending",
    "checking": "pending",
    "unknown": "attention",
    "blocked": "attention",
    "published": "published",
    "cancelled": "cancelled",
}
SIZE = 12


def _index(db, site, status):
    counts = dict.fromkeys(("all", *GROUP.values()), 0)
    names, matching = {}, []
    waiting = False
    rows = db.execute(
        """SELECT id,json_extract(data,'$.name') AS name,json_extract(data,'$.site') AS site,
                  json_extract(data,'$.state') AS state,json_extract(data,'$.command') AS command,
                  json_extract(data,'$.checking') AS checking,json_extract(data,'$.url') AS url,
                  json_extract(data,'$.next_check') AS next_check,json_extract(data,'$.reconcile_at') AS reconcile_at
           FROM objects WHERE kind=? ORDER BY rowid DESC""",
        (KIND,),
    )
    for raw in rows:
        names.setdefault(raw["site"], raw["name"])
        if site and site != raw["site"]:
            continue
        view = progress(db, dict(raw))
        group = GROUP.get(view["state"], "attention")
        counts["all"] += 1
        counts[group] += 1
        if group == "pending" or raw["reconcile_at"] or raw["next_check"]:
            waiting = True
        if status in ("all", group):
            matching.append((raw["id"], view))
    return names, counts, matching, waiting


def listing(store, *, status="all", site="", page=1):
    if (
        not store.workspace
        or type(page) is not int
        or page < 1
        or status not in ("all", *GROUP.values())
    ):
        raise ValueError("请选择有效的分发状态和页码")
    with store.connection() as db:
        db.execute("BEGIN")
        names, counts, matches, waiting = _index(db, site, status)
        pages = max(1, (len(matches) + SIZE - 1) // SIZE)
        page = min(page, pages)
        keys = dict(matches[(page - 1) * SIZE : page * SIZE])
        records = db.execute(
            """SELECT id,data FROM objects WHERE kind=? AND id IN (SELECT value FROM json_each(?))
               ORDER BY rowid DESC""",
            (KIND, json.dumps(list(keys))),
        )
        items = [
            {**_public(json.loads(raw)), **keys[ident]} for ident, raw in records
        ]
        manage = (
            active(store, db) and scope_account(store, db) == store.scope["account"]
        )
    return {
        "items": items,
        "counts": counts,
        "total": len(matches),
        "page": page,
        "total_pages": pages,
        "sites": [{"site": key, "name": label} for key, label in names.items()],
        "can_manage": manage,
        "waiting": waiting and manage,
    }

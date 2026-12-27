"""Earlier unconfirmed editor handoffs attributable to a recently observed, live account."""
from datetime import UTC, datetime
import json
import time
from zoneinfo import ZoneInfo

from .. import login_status, manual_platforms, web_draft_checks, web_draft_transfer
from ..policy import local_day
from ..web_draft_discrepancies import OPEN
from ..web_draft_history import PENDING

EVIDENCE_PROTOCOL = 2
DIFFERENCES = """ FROM directory.web_draft_evidence e
    JOIN directory.web_draft_origins o ON o.effect=e.effect
    JOIN directory.web_draft_transfers t ON t.effect=e.effect AND t.topic=e.topic
    WHERE e.topic=? AND """ + OPEN

SOURCE = """ FROM directory.web_draft_transfers t
    JOIN directory.web_draft_origins o ON o.effect=t.effect
    LEFT JOIN directory.web_draft_reviews v ON v.effect=t.effect
    WHERE t.topic=? AND """ + PENDING


def protocol(body):
    if body.get("carryover_drafts") is not True:
        return 0
    return EVIDENCE_PROTOCOL if body.get("carryover_evidence") is True else 1


def available(store, db, version=EVIDENCE_PROTOCOL):
    if not store.workspace:
        return False
    args = (store.scope["id"],)
    if db.execute("SELECT 1" + SOURCE + " LIMIT 1", args).fetchone():
        return True
    return version == EVIDENCE_PROTOCOL and bool(db.execute("SELECT 1" + DIFFERENCES + " LIMIT 1", args).fetchone())


def _sites(store, db):
    from ..web_automation import digest
    from ..web_control import scope_account
    from ..worker_heartbeat import connected

    slot = store.scope["account"]
    if scope_account(store, db) != slot:
        return
    pages = login_status.manual_sites(store, db)
    for site, raw in db.execute(
        "SELECT platform,record FROM directory.account_logins WHERE account_id=?", (slot,)
    ):
        if site not in pages:
            continue
        worker = json.loads(raw).get("worker")
        login = web_draft_checks.recent_login(db, slot, site, worker) if worker else None
        if not login or not connected(db, worker):
            continue
        target = (manual_platforms.learning_origin(db, site, slot), digest(login["account_id"]))
        yield web_draft_checks.owner_key(store.scope["id"], target), site, pages[site]["name"]


def _waiting(db, topic, cutoff, version):
    # One manuscript may have an open editor review and several public differences.
    # Only the oldest *pending* observation sets the day for that manuscript.
    sql = "SELECT o.owner,t.effect,t.started AS since,0 AS issue" + SOURCE + " AND t.started>=0 AND t.started<?"
    params = [topic, min(cutoff, time.time() - web_draft_transfer.TRANSFER_SECONDS)]
    if version == EVIDENCE_PROTOCOL:
        sql += (" UNION ALL SELECT o.owner,e.effect,unixepoch(e.observed),1" + DIFFERENCES +
                " AND unixepoch(e.observed) IS NOT NULL AND unixepoch(e.observed)<?")
        params.extend([topic, cutoff])
    rows = db.execute("""WITH entries AS (""" + sql + """), unique_items AS (
            SELECT owner,effect,min(since) AS first,max(issue) AS issue FROM entries GROUP BY owner,effect)
            SELECT owner,count(*),min(first),sum(issue) FROM unique_items GROUP BY owner""", params)
    return {owner: (count, first, differences) for owner, count, first, differences in rows}


def backlog(store, db, policy, day, *, detail=False, version=EVIDENCE_PROTOCOL):
    if not available(store, db, version):
        return None
    cutoff = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(policy["timezone"])).timestamp()
    pending = _waiting(db, store.scope["id"], cutoff, version)
    if not pending:
        return None
    sites = []
    for owner, site, name in _sites(store, db):
        if owner in pending:
            total, first, differences = pending.pop(owner)
            oldest = local_day(policy, datetime.fromtimestamp(first, UTC))
            item = dict(site=site, name=name, total=total, oldest_day=oldest)
            if differences:
                item["differences"] = differences
            sites.append(item)
    if not sites:
        return None
    sites.sort(key=lambda item: (item["oldest_day"], item["site"]))
    result = dict(total=sum(item["total"] for item in sites), oldest_day=sites[0]["oldest_day"])
    if differences := sum(item.get("differences", 0) for item in sites):
        result["differences"] = differences
    if detail:
        result["sites"] = sites
    return result

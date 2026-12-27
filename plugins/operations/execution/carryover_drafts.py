"""Earlier unconfirmed editor handoffs attributable to a recently observed, live account."""
from datetime import UTC, datetime
import json
import time
from zoneinfo import ZoneInfo

from .. import login_status, manual_platforms, web_draft_checks, web_draft_transfer
from ..policy import local_day
from ..web_draft_history import PENDING

SOURCE = """ FROM directory.web_draft_transfers t
    JOIN directory.web_draft_origins o ON o.effect=t.effect
    LEFT JOIN directory.web_draft_reviews v ON v.effect=t.effect
    WHERE t.topic=? AND """ + PENDING


def available(store, db):
    return bool(store.workspace and db.execute("SELECT 1" + SOURCE + " LIMIT 1", (store.scope["id"],)).fetchone())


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


def backlog(store, db, policy, day, *, detail=False):
    if not available(store, db):
        return None
    # Even across local midnight the guest may still be finishing its original readback.
    cutoff = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(policy["timezone"])).timestamp()
    cutoff = min(cutoff, time.time() - web_draft_transfer.TRANSFER_SECONDS)
    rows = db.execute("SELECT o.owner,count(*),min(t.started)" + SOURCE +
                      " AND t.started>=0 AND t.started<? GROUP BY o.owner", (store.scope["id"], cutoff))
    pending = {owner: (count, first) for owner, count, first in rows}
    if not pending:
        return None
    sites = []
    for owner, site, name in _sites(store, db):
        if owner in pending:
            total, first = pending.pop(owner)
            oldest = local_day(policy, datetime.fromtimestamp(first, UTC))
            sites.append(dict(site=site, name=name, total=total, oldest_day=oldest))
    if not sites:
        return None
    sites.sort(key=lambda item: (item["oldest_day"], item["site"]))
    result = dict(total=sum(item["total"] for item in sites), oldest_day=sites[0]["oldest_day"])
    if detail:
        result["sites"] = sites
    return result

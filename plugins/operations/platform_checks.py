"""Read-only account and topic checks. A past receipt is never a new grant."""
import json
import re

from .business_run import active
from .interaction.authorization import selected
from .policy import stored_policy
from .session_authority import revision
from .web_control import block_reason, scope_account


def stable_author(who):
    return (isinstance(who, str) and not who.startswith("web-") and who != "人工发布"
            and bool(re.fullmatch(r"[\w.@-]{1,128}", who)))


def _login(db, slot, site):
    row = db.execute("""SELECT record FROM directory.account_logins
                        WHERE account_id=? AND platform=?""", (slot, site)).fetchone()
    record = json.loads(row[0]) if row else {}
    who = record.get("account_id", "")
    return who if record.get("state") == "logged_in" and stable_author(who) else ""


def binding(store, db, site, payload=None):
    from .web_automation import digest

    if not store.workspace:
        return None
    scope = store.scope
    slot = scope["account"]
    who = _login(db, slot, site)
    if not who:
        return None
    if payload and any(payload.get(key) not in (None, "", who)
                       for key in ("account_id", "expected_identity", "expected_uid")):
        return None
    login = (revision(db, "login", slot) if site == "xiaohongshu"
             else revision(db, "scheduled_login", slot + ":" + site))
    return digest([scope["business_id"], scope["id"], scope["run_epoch"], slot, site, who, login,
                   revision(db, "binding", scope["business_id"])])


def _inbox(policy, site, authorized):
    from .scheduled_inboxes import sources_for

    if site in ("xiaohongshu", "zhihu"):
        return "selected" if selected(policy, site) else "off"
    grant = policy["scheduled_inboxes"].get(site)
    if not grant:
        return "off"
    if grant != authorized.get(site):
        return "changed"
    return "selected" if sources_for(policy, site) else "no_sources"


def report(store):
    from . import inbox_rotation, scheduled_inboxes, web_activity
    from .worker_heartbeat import connected

    with store.connection() as db:
        db.execute("BEGIN")
        if not store.workspace or not active(store, db) or scope_account(store, db) != store.scope["account"]:
            raise ValueError("请切回当前业务与账号后刷新")
        policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
        names = scheduled_inboxes.names_for(store, db)
        issues = {}
        authorized = {row["site"]: row["binding"] for row in scheduled_inboxes.options(store, db, issues=issues)}
        ranks = inbox_rotation.priorities(store, db, policy, authorized)
        stamps = {site: None if site in issues else binding(store, db, site) for site in names}
        latest = {site: {} for site in names}
        for event, receipt in web_activity.history(db):
            site = event["site"]
            if stamps.get(site) and event.get("binding") == stamps[site]:
                latest[site].setdefault(receipt["intent"], receipt)
        platforms = [
            dict(site=site, name=name, verified_account=bool(stamps[site]),
                 distribution=bool(policy["web_distribution"] and site != "xiaohongshu"),
                 inbox=_inbox(policy, site, authorized), drafts=site in policy["inbox_drafts"],
                 inbox_issue=issues.get(site, {}).get("reason"),
                 draft_priority=ranks.get(site),
                 receipts=list(latest[site].values()))
            for site, name in names.items()
        ]
        return dict(platforms=platforms, worker_online=connected(db),
                    enabled=bool(policy["enabled"] and not policy["paused"]),
                    held=bool(block_reason(db)), replies=bool(policy["allowed"]["reply"]))

"""Attribute a custom-site reply reservation to the original account across registrations."""
import json

from ..portable_site_replies import account_scope

SCHEMA = """
CREATE TABLE IF NOT EXISTS site_reply_charges(
 charge_id TEXT PRIMARY KEY REFERENCES principal_charges(charge_id) ON DELETE CASCADE,
 account_key TEXT);
CREATE INDEX IF NOT EXISTS site_reply_usage ON site_reply_charges(account_key,charge_id);
-- Even an older client can reserve and charge a reply without ever claiming it.
CREATE TRIGGER IF NOT EXISTS collect_site_reply_charge AFTER INSERT ON principal_charges
 WHEN NEW.platform GLOB 'manual-*' AND EXISTS (
  SELECT 1 FROM charges WHERE id=NEW.charge_id AND kind='reply')
 BEGIN INSERT OR IGNORE INTO site_reply_charges(charge_id) VALUES(NEW.charge_id); END;
"""
PENDING = """SELECT c.topic_id FROM site_reply_charges r JOIN charges c ON c.id=r.charge_id
             WHERE r.account_key IS NULL"""


def account_key(origin, principal):
    from ..web_automation import digest

    return digest(["custom-reply-budget-v1", *account_scope(origin, principal)])


def bind(db, prefix, charge, payload):
    key = account_key(payload["origin"], payload["account_id"])
    db.execute(f"""INSERT INTO {prefix}site_reply_charges(charge_id,account_key) VALUES(?,?)
                   ON CONFLICT(charge_id) DO UPDATE SET account_key=excluded.account_key
                   WHERE account_key IS NULL""", (charge, key))


def used(db, origin, principal, day):
    return db.execute("""SELECT coalesce(sum(c.amount),0)
        FROM directory.site_reply_charges r JOIN directory.charges c ON c.id=r.charge_id
        WHERE r.account_key=? AND c.kind='reply' AND c.day=?""",
        (account_key(origin, principal), day)).fetchone()[0]


def snapshot(store, db, row, review):
    from ..manual_platforms import learning_origin
    from ..policy import local_day
    from ..workspace_execution import budget_day
    from . import principals

    _, slot, site, _ = review.book
    limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    day = budget_day(store, local_day(review.policy), limits)
    origin = learning_origin(db, site, slot)
    total = principals.used(db, slot, site, row["account"], "reply", day, origin=origin)
    return {"day": day, "used": total, "limit": limits["reply"]}

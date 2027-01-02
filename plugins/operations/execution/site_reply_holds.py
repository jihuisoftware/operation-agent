"""Retain custom-site reply permits across local site and slot changes."""
import json

from ..portable_site_replies import effect

SCHEMA = """
CREATE TABLE IF NOT EXISTS site_reply_holds(effect TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS site_reply_imports(topic TEXT NOT NULL, command TEXT NOT NULL,
 PRIMARY KEY(topic,command));
-- Older clients do not know the cross-registration guard. Flag their claims
-- for reconciliation with the original topic when this version reopens it.
CREATE TRIGGER IF NOT EXISTS collect_site_reply_claim AFTER INSERT ON principal_leases
 WHEN NEW.platform GLOB 'manual-*' AND EXISTS (
   SELECT 1 FROM principal_targets WHERE topic=NEW.topic AND record=NEW.command_id AND operation='reply')
 BEGIN INSERT OR IGNORE INTO site_reply_imports VALUES(NEW.topic,NEW.command_id); END;
"""


def blocked(db, key):
    if db.execute("SELECT 1 FROM directory.site_reply_holds WHERE effect=?", (key,)).fetchone():
        return f"本配置已为该账号的同一评论发放过发送许可，请核对原回复，勿重复发送（回复核对编号 {key[:16]}）"
    return None


def remember(db, payload):
    key = effect(payload, "reply")
    if key and not db.execute("INSERT OR IGNORE INTO directory.site_reply_holds VALUES (?)", (key,)).rowcount:
        from .principals import ReservedEffect
        raise ReservedEffect(blocked(db, key))


def restore(db, ledger):
    # A reservation, a worker claim or a charge alone does not imply a submit.
    if not ledger.execute("SELECT 1 FROM sqlite_master WHERE name='write_permits'").fetchone():
        return
    rows = ledger.execute("""SELECT c.payload FROM write_permits p
        JOIN write_attempts a ON a.id=p.attempt JOIN commands c ON c.id=a.command_id
        WHERE p.operation='reply' AND a.platform GLOB 'manual-*' AND c.kind='message_review'
        AND json_extract(c.payload,'$.source')='site_reply' AND json_extract(c.payload,'$.verify_only')=0""")
    for raw, in rows:
        key = effect(json.loads(raw), "reply")
        if key:
            db.execute("INSERT OR IGNORE INTO site_reply_holds VALUES (?)", (key,))

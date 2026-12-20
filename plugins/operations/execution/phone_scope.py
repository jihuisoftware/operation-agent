"""Pin the slots touched by a phone takeover across reconnects and login changes."""
import hashlib
import json
import time
from collections import defaultdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_control_slots(
 revision INTEGER NOT NULL REFERENCES phone_controls(revision) ON DELETE CASCADE,
 slot TEXT NOT NULL, PRIMARY KEY(revision,slot));
CREATE INDEX IF NOT EXISTS phone_slot_revision ON phone_control_slots(slot,revision);
CREATE TABLE IF NOT EXISTS phone_control_subjects(
 revision INTEGER NOT NULL REFERENCES phone_controls(revision) ON DELETE CASCADE,
 subject TEXT NOT NULL, PRIMARY KEY(revision,subject));
CREATE TRIGGER IF NOT EXISTS phone_control_origin AFTER INSERT ON phone_controls
 WHEN NEW.account IS NOT NULL BEGIN
 INSERT OR IGNORE INTO phone_control_slots VALUES(NEW.revision,NEW.account); END;
CREATE TRIGGER IF NOT EXISTS phone_control_retire AFTER UPDATE OF released ON phone_controls
 WHEN NEW.released IS NOT NULL BEGIN
 DELETE FROM phone_control_subjects WHERE revision=NEW.revision; END;
INSERT OR IGNORE INTO phone_control_slots SELECT revision,account FROM phone_controls WHERE account IS NOT NULL;
"""


def _subject(platform, principal):
    return hashlib.sha256(json.dumps([platform, principal], separators=(",", ":")).encode()).hexdigest()


def _observations(db, prefix):
    by_slot = defaultdict(set)
    slots = defaultdict(set)
    for account, platform, raw in db.execute(
            f"SELECT account_id,platform,coalesce(evidence,record) FROM {prefix}account_logins"):
        record = json.loads(raw)
        principal = record.get("account_id")
        if record.get("state") != "logged_in" or not isinstance(principal, str) or not principal.strip():
            continue
        subject = _subject(platform, principal)
        by_slot[account].add(subject)
        slots[subject].add(account)
    # A lease can still be draining after that browser reported a different login.
    # Its target can block a handover, but never establishes a login on the owner.
    for account, platform, principal in db.execute(
            f"SELECT account,platform,principal FROM {prefix}principal_leases WHERE expires>?", (time.time(),)):
        slots[_subject(platform, principal)].add(account)
    return by_slot, slots


def _members(account, subjects, slots):
    return {account} | {alias for key in subjects for alias in slots[key]}


def candidates(db, account):
    by_slot, slots = _observations(db, "directory.")
    return _members(account, by_slot[account], slots)


def refresh(db, prefix="directory."):
    """Join later observations to active holds. Never rewrite historical handovers."""
    from .endpoints import suspend

    holds = db.execute(f"SELECT revision,account FROM {prefix}phone_controls WHERE released IS NULL").fetchall()
    if not holds:
        return
    by_slot, slots = _observations(db, prefix)
    for revision, account in holds:
        subjects = by_slot[account]
        db.executemany(f"INSERT OR IGNORE INTO {prefix}phone_control_subjects VALUES (?,?)",
                       [(revision, key) for key in subjects])
        pinned = db.execute(f"SELECT subject FROM {prefix}phone_control_subjects WHERE revision=?", (revision,))
        for slot in _members(account, (row[0] for row in pinned), slots):
            added = db.execute(f"INSERT OR IGNORE INTO {prefix}phone_control_slots VALUES (?,?)",
                               (revision, slot)).rowcount
            if added:
                suspend(db, slot, prefix)


def last_revision(db, slot, prefix="directory."):
    return db.execute(f"SELECT coalesce(max(revision),0) FROM {prefix}phone_control_slots WHERE slot=?",
                      (slot,)).fetchone()[0]


def draining(db, revision, prefix, now):
    return db.execute(f"""SELECT 1 FROM {prefix}phone_control_slots s
        WHERE s.revision=? AND (
          EXISTS(SELECT 1 FROM {prefix}account_leases a WHERE a.account_id=s.slot AND a.expires>?) OR
          EXISTS(SELECT 1 FROM {prefix}principal_leases p WHERE p.account=s.slot AND p.expires>?))
        LIMIT 1""", (revision, now, now)).fetchone() is not None

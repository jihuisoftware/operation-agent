"""Live scope checks for a fixed operations agent. Never rebuild the model prefix here."""
from dataclasses import dataclass
import json

from hermes_constants import get_hermes_home

from .business_run import active

STALE = "运营会话范围或授权已变化，请按当前设置重新开始"

# The before-insert trigger can compare the old row before INSERT OR REPLACE removes it.
# Ignore worker names, observation timestamps and repeated login checks.
SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_revisions(
    kind TEXT NOT NULL, owner TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(kind,owner));
CREATE TRIGGER IF NOT EXISTS agent_binding AFTER UPDATE OF account ON businesses
WHEN NEW.account IS NOT OLD.account BEGIN
    INSERT INTO agent_revisions VALUES ('binding', NEW.id, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS agent_login BEFORE INSERT ON account_logins
WHEN NEW.platform='xiaohongshu' AND NOT EXISTS(
    SELECT 1 FROM account_logins WHERE account_id=NEW.account_id AND platform=NEW.platform
    AND json_extract(record,'$.state') IS json_extract(NEW.record,'$.state')
    AND json_extract(record,'$.account_id') IS json_extract(NEW.record,'$.account_id')
) BEGIN
    INSERT INTO agent_revisions VALUES ('login', NEW.account_id, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS agent_hold AFTER UPDATE OF held,conflict ON accounts
WHEN OLD.held IS NOT NEW.held OR OLD.conflict IS NOT NEW.conflict BEGIN
    INSERT INTO agent_revisions VALUES ('login', NEW.id, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS scheduled_inbox_login BEFORE INSERT ON account_logins
WHEN NEW.platform NOT IN ('xiaohongshu','zhihu') AND NOT EXISTS(
    SELECT 1 FROM account_logins WHERE account_id=NEW.account_id AND platform=NEW.platform
    AND json_extract(record,'$.state') IS json_extract(NEW.record,'$.state')
    AND json_extract(record,'$.account_id') IS json_extract(NEW.record,'$.account_id')
) BEGIN
    INSERT INTO agent_revisions VALUES ('scheduled_login', NEW.account_id||':'||NEW.platform, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
-- A separate trigger also upgrades databases with the existing inbox trigger.
-- An approval from before Zhihu login tracking has no provable continuity.
INSERT OR IGNORE INTO agent_revisions(kind,owner,version)
    SELECT 'scheduled_login', account_id||':zhihu', 1 FROM account_logins WHERE platform='zhihu';
CREATE TRIGGER IF NOT EXISTS zhihu_distribution_login BEFORE INSERT ON account_logins
WHEN NEW.platform='zhihu' AND NOT EXISTS(
    SELECT 1 FROM account_logins WHERE account_id=NEW.account_id AND platform=NEW.platform
    AND json_extract(record,'$.state') IS json_extract(NEW.record,'$.state')
    AND json_extract(record,'$.account_id') IS json_extract(NEW.record,'$.account_id')
) BEGIN
    INSERT INTO agent_revisions VALUES ('scheduled_login', NEW.account_id||':zhihu', 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS manual_site_login BEFORE INSERT ON account_logins
WHEN NEW.platform GLOB 'manual-*' AND NOT EXISTS(
    SELECT 1 FROM account_logins WHERE account_id=NEW.account_id AND platform=NEW.platform
    AND json_extract(record,'$.state') IS json_extract(NEW.record,'$.state')
    AND json_extract(record,'$.account_id') IS json_extract(NEW.record,'$.account_id')
) BEGIN
    INSERT INTO agent_revisions VALUES ('manual_login', NEW.account_id||':'||NEW.platform, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS web_takeover_start AFTER UPDATE OF held ON accounts
WHEN OLD.held=0 AND NEW.held=1 BEGIN
    INSERT INTO agent_revisions VALUES ('web_takeover', NEW.id, 1)
    ON CONFLICT(kind,owner) DO UPDATE SET version=version+1;
END;
"""


def revision(db, kind, owner, prefix="directory."):
    row = db.execute(f"SELECT version FROM {prefix}agent_revisions WHERE kind=? AND owner=?",
                     (kind, owner)).fetchone()
    return row[0] if row else 0


@dataclass(frozen=True)
class Authority:
    home: str
    business: str
    topic: str
    epoch: int
    slot: str
    version: int
    run: str | None
    batch: str | None
    binding: int
    account_revision: tuple


def _account(store, db, slot, principal):
    from . import phone_control
    from .web_control import block_reason

    row = db.execute("""SELECT record FROM directory.account_logins
                      WHERE account_id=? AND platform='xiaohongshu'""", (slot,)).fetchone()
    login = json.loads(row[0]) if row else {}
    if login.get("state") != "logged_in" or login.get("account_id") != principal or block_reason(db):
        raise ValueError(STALE)
    return revision(db, "login", slot), phone_control.revision(store, db)


def capture(store, principal):
    from .plan_controls import check_cancelled
    check_cancelled(store)
    scope = store.scope or {}
    slot = scope.get("account", "")
    binding, account = 0, ()
    with store.connection() as db:
        db.execute("BEGIN")
        version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
        if store.workspace:
            from .web_control import scope_account
            if not active(store, db) or scope_account(store, db) != slot:
                raise ValueError(STALE)
            binding = revision(db, "binding", scope["business_id"])
            if principal:
                account = _account(store, db, slot, principal)
    return Authority(str(get_hermes_home()), scope.get("business_id", ""), scope.get("id", ""),
                     scope.get("run_epoch", 0), slot, version, store.current_run_id, store.manual_run_id,
                     binding, account)

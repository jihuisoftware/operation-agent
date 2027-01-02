"""Immutable platform identity for shared-account effects and daily usage."""
import hashlib
import json

from . import site_reply_holds, site_reply_quota

SCHEMA = """
CREATE TABLE IF NOT EXISTS principal_charges(
 charge_id TEXT PRIMARY KEY REFERENCES charges(id) ON DELETE CASCADE,
 platform TEXT NOT NULL, principal TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS principal_usage ON principal_charges(platform,principal,charge_id);
CREATE TABLE IF NOT EXISTS principal_targets(
 platform TEXT NOT NULL, principal TEXT NOT NULL, operation TEXT NOT NULL, target_hash TEXT NOT NULL,
 slot TEXT NOT NULL, topic TEXT NOT NULL, record TEXT NOT NULL,
 PRIMARY KEY(platform,principal,operation,target_hash,slot,topic,record));
CREATE INDEX IF NOT EXISTS principal_origin ON principal_targets(topic,record);
CREATE INDEX IF NOT EXISTS charge_topic ON charges(topic_id,account_id);
CREATE TABLE IF NOT EXISTS principal_imports(
 topic TEXT NOT NULL, origin TEXT NOT NULL, PRIMARY KEY(topic,origin));
CREATE TRIGGER IF NOT EXISTS principal_charge_insert AFTER INSERT ON charges
 WHEN NEW.account_id!='' BEGIN
 INSERT OR IGNORE INTO principal_imports VALUES (NEW.topic_id,NEW.id); END;
CREATE TRIGGER IF NOT EXISTS principal_publication_insert AFTER INSERT ON account_actions
 WHEN NEW.kind='publish' AND NOT EXISTS (
   SELECT 1 FROM principal_targets WHERE topic=NEW.topic_id AND record=NEW.action_id) BEGIN
 INSERT OR IGNORE INTO principal_imports VALUES (NEW.topic_id,NEW.action_id); END;
""" + site_reply_holds.SCHEMA + site_reply_quota.SCHEMA


class ReservedEffect(ValueError):
    """An existing reservation blocks one target, not the entire account."""


def publication_owner(db, slot):
    """Only a platform observation can bind an account-wide calendar."""
    row = db.execute("""SELECT a.identity,l.record FROM directory.accounts a
                      JOIN directory.account_logins l ON a.id=l.account_id
                      WHERE a.id=? AND l.platform='xiaohongshu' AND a.conflict=''""", (slot,)).fetchone()
    if row and row["identity"]:
        login = json.loads(row["record"])
        if login.get("state") == "logged_in" and login.get("account_id") == row["identity"]:
            return row["identity"]
    return ""


def calendar_key(principal):
    return "publish-principal:" + hashlib.sha256(principal.encode()).hexdigest()


def usage(db, slot, platform, principal, kind, day=None):
    """Both the existing slot ceiling and the account ceiling must have room.

    Count each ledger separately. A reservation in both domains is not two actions.
    """
    date = " AND c.day=?" if day is not None else ""
    args = (day,) if day is not None else ()
    by_slot = f"""SELECT c.day,sum(c.amount) AS used FROM directory.charges c
                 WHERE c.account_id=? AND c.kind=?{date} GROUP BY c.day"""
    params = (slot, kind, *args)
    if not principal or not slot:
        return dict(db.execute(by_slot, params))
    by_account = f"""SELECT c.day,sum(c.amount) AS used FROM directory.principal_charges p
                     JOIN directory.charges c ON c.id=p.charge_id
                     WHERE p.platform=? AND p.principal=? AND c.kind=?{date} GROUP BY c.day"""
    return dict(db.execute(f"SELECT day,max(used) FROM ({by_slot} UNION ALL {by_account}) GROUP BY day",
                           (*params, platform, principal, kind, *args)))


def used(db, slot, platform, principal, kind, day, *, origin=None):
    total = usage(db, slot, platform, principal, kind, day).get(day, 0)
    if kind == "reply" and platform.startswith("manual-"):
        return max(total, site_reply_quota.used(db, origin, principal, day))
    return total


def original_charge(db, key, day, slot, principal):
    return db.execute("""SELECT 1 FROM directory.charges c
                      LEFT JOIN directory.principal_charges p ON p.charge_id=c.id
                      WHERE c.id=? AND c.day=? AND c.kind='publish'
                      AND ((p.platform='xiaohongshu' AND p.principal=?) OR
                           (p.charge_id IS NULL AND c.account_id=?))""",
                      (key, day, principal, slot)).fetchone() is not None


def target_hash(payload):
    target = [payload["target"]]
    if payload.get("kind") == "dm":
        target.append(payload.get("item", {}).get("thread_id"))
    return hashlib.sha256(json.dumps(target, separators=(",", ":")).encode()).hexdigest()


def effects(payload):
    if "kind" in payload:
        return (payload["kind"],)
    return tuple(op for op in payload["proposal"]["actions"] if op not in payload.get("previously_verified", {}))


def key(payload, operation):
    return (payload.get("platform", "xiaohongshu"), payload["account_id"], operation, target_hash(payload))


def check(db, slot, payload):
    """A different slot cannot issue an unrelated retry of an already reserved effect."""
    from ..portable_effects import check as check_transfer
    check_transfer(db, payload)
    for operation in effects(payload):
        if operation == "publish":
            continue  # publication_shared applies the full prior-attempt and manual-clearance rules
        if db.execute("""SELECT 1 FROM directory.principal_targets
                      WHERE platform=? AND principal=? AND operation=? AND target_hash=? AND slot!=? LIMIT 1""",
                      (*key(payload, operation), slot)).fetchone():
            raise ReservedEffect("此平台账号已在其他账号位置办理同一目标，请先核对原记录，不能重复执行")


def record(db, slot, topic, payload, charge, identity, *, prefix="directory."):
    """Bind the charge and each target before the enclosing reservation commits."""
    platform = payload.get("platform", "xiaohongshu")
    principal = payload["account_id"]
    if not isinstance(principal, str) or not principal.strip() or not isinstance(platform, str) or not platform:
        raise ValueError("平台实际账号未确认，不能登记写入")
    if charge:
        db.execute(f"INSERT OR IGNORE INTO {prefix}principal_charges VALUES (?,?,?)", (charge, platform, principal))
        if platform.startswith("manual-") and payload.get("source") == "site_reply":
            site_reply_quota.bind(db, prefix, charge, payload)
        db.execute(f"DELETE FROM {prefix}principal_imports WHERE topic=? AND origin=?", (topic, charge))
    for operation in effects(payload):
        db.execute(f"INSERT OR IGNORE INTO {prefix}principal_targets VALUES (?,?,?,?,?,?,?)",
                   (*key(payload, operation), slot, topic, identity))


def _check_limit(store, db, command, payload, slot, platform, principal):
    from ..account_calendar import action_limit
    from ..policy import local_day
    from ..workspace_execution import budget_day

    kind = payload.get("kind", payload.get("source", command["kind"]))
    limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    policy = json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0])
    limit = action_limit(store, db, kind, limits)
    charge = payload.get("publication_charge_id") or (store.scope["id"] + ":" + command["action_id"]
                                                       if command["action_id"] else command["id"])
    reservation = db.execute("SELECT day FROM directory.charges WHERE id=?", (charge,)).fetchone()
    day = reservation[0] if reservation else budget_day(store, local_day(policy), limits)
    if (policy["limits"][kind] <= 0 or limit <= 0
            or used(db, slot, platform, principal, kind, day, origin=payload.get("origin")) > limit):
        raise ValueError("账号共享额度已变化，已停止提交，请核对原记录")


def check_submission(store, db, command, payload):
    from ..web_control import scope_account
    slot = scope_account(store, db)
    expected = payload.get("account_id")
    platform = payload.get("platform", "xiaohongshu")
    row = db.execute("""SELECT record FROM directory.account_logins
                     WHERE account_id=? AND platform=?""", (slot, platform)).fetchone()
    login = json.loads(row[0]) if row else {}
    if (slot != store.scope["account"] or not isinstance(expected, str) or not expected.strip()
            or login.get("state") != "logged_in"
            or login.get("account_id") != expected):
        raise ValueError("提交前未确认实际登录账号，请重新检查登录")
    if payload.get("target"):
        check(db, slot, payload)
    _check_limit(store, db, command, payload, slot, platform, expected)

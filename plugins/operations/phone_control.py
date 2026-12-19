"""Manual phone control survives a lost window. Only an explicit release ends it."""
import json
import re
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_controls(
 revision INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
 account TEXT, epoch INTEGER, started REAL, released REAL);
CREATE UNIQUE INDEX IF NOT EXISTS phone_control_live ON phone_controls(account) WHERE released IS NULL;
CREATE INDEX IF NOT EXISTS phone_control_revision ON phone_controls(account,revision);
"""
BLOCKED = "手机正在人工接管，账号自动操作已暂停"
CHANGED = "手机接管后原写入许可已失效，请重新核对"


def held(db, account, prefix="directory."):
    return bool(db.execute(f"SELECT 1 FROM {prefix}phone_controls WHERE account=? AND released IS NULL",
                           (account,)).fetchone())


def revision(store, db):
    if not store.workspace:
        return 0
    from .web_control import scope_account
    return db.execute("SELECT coalesce(max(revision),0) FROM directory.phone_controls WHERE account=?",
                      (scope_account(store, db),)).fetchone()[0]


def stamp(store, db, payload):
    """Fence pre-takeover writes even if no worker poll occurs until after release."""
    version = revision(store, db)
    if version:
        from .web_control import scope_account
        if held(db, scope_account(store, db)):
            raise ValueError(BLOCKED)
        return {**payload, "phone_revision": version}
    return payload


def stale(store, db, payload):
    return payload.get("phone_revision", 0) != revision(store, db)


def check_permission(store, db, payload):
    """A device hand-back cannot attest to a platform login."""
    from .web_control import scope_account
    account = scope_account(store, db)
    if held(db, account) or stale(store, db, payload):
        raise ValueError(CHANGED)
    if not payload.get("phone_revision"):
        return
    row = db.execute(
        """SELECT c.released,l.record FROM directory.phone_controls c
           LEFT JOIN directory.account_logins l ON l.account_id=c.account AND l.platform=?
           WHERE c.account=? AND c.revision=?""",
        (payload.get("platform", "xiaohongshu"), account, payload["phone_revision"]),
    ).fetchone()
    login = json.loads(row["record"]) if row and row["record"] else {}
    if (login.get("state") != "logged_in" or not login.get("account_id")
            or login["account_id"] != payload.get("account_id")
            or not row["released"] < login.get("checked", 0) <= time.time()):
        raise ValueError("手机接管已结束，请先在运营平台重新检查对应账号的登录状态")


def _state(db, account, epoch, prefix=""):
    now = time.time()
    if db.execute(f"SELECT 1 FROM {prefix}account_leases WHERE account_id=? AND expires>?",
                  (account, now)).fetchone():
        return "waiting"
    # An already granted submission can outlive its worker; do not promise it was cancelled.
    if db.execute("SELECT 1 FROM operator.submissions WHERE epoch=? AND expires>?", (epoch, now)).fetchone():
        return "waiting"
    return "held"


def _pause(directory, body):
    from .business_run import active
    from .execution.endpoints import suspend
    from .search_lesson_quality import takeover
    from .web_control import account_state, scope_account

    if set(body) != {"action", "id", "business", "topic", "account", "epoch"} or type(body["epoch"]) is not int:
        raise ValueError("手机接管范围不完整")
    for key in ("account", "business", "topic"):
        if not isinstance(body[key], str) or not re.fullmatch("[a-f0-9]{32}", body[key]):
            raise ValueError("手机接管范围无效")
    store = directory.store(body["business"], body["topic"])
    account = body["account"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db) or scope_account(store, db) != account or store.scope["run_epoch"] != body["epoch"]:
            raise ValueError("业务或账号已变化，请刷新后重试")
        old = db.execute("SELECT account,epoch,released FROM directory.phone_controls WHERE id=?", (body["id"],)).fetchone()
        if old:
            if old["released"] is not None:
                return "released"
            if old["account"] != account or old["epoch"] != body["epoch"]:
                raise ValueError("接管记录不属于当前账号")
            return _state(db, account, body["epoch"], "directory.")
        if account_state(db, account)["held"]:
            return "occupied"
        takeover(store, db, account)
        suspend(db, account, "directory.")
        db.execute("INSERT INTO directory.phone_controls(id,account,epoch,started) VALUES (?,?,?,?)",
                   (body["id"], account, body["epoch"], time.time()))
        return _state(db, account, body["epoch"], "directory.")


def _inspect(directory, identity, release):
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE" if release else "BEGIN")
        row = db.execute("SELECT account,epoch,released FROM phone_controls WHERE id=?", (identity,)).fetchone()
        if not row:
            if not release:
                return "unconfirmed"
            # The acquire POST may still be in flight after an IPC/network timeout.
            db.execute("INSERT INTO phone_controls(id,released) VALUES (?,?)", (identity, time.time()))
            return "released"
        if row["released"] is not None:
            return "released"
        state = _state(db, row["account"], row["epoch"])
        if not release or state == "waiting":
            return state
        db.execute("UPDATE phone_controls SET released=? WHERE id=?", (time.time(), identity))
        return "released"


def control(directory, body):
    identity = body.get("id")
    if not isinstance(identity, str) or len(identity) != 36 or str(uuid.UUID(identity)) != identity:
        raise ValueError("接管编号无效")
    if body.get("action") == "pause":
        return {"state": _pause(directory, body)}
    if set(body) != {"action", "id"} or body["action"] not in ("status", "release"):
        raise ValueError("手机接管操作无效")
    return {"state": _inspect(directory, identity, body["action"] == "release")}

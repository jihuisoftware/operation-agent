"""Manual phone control survives a lost window. Only an explicit release ends it."""
import json
import re
import time
import uuid

from .execution import phone_scope

SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_controls(
 revision INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
 account TEXT, epoch INTEGER, started REAL, released REAL);
CREATE UNIQUE INDEX IF NOT EXISTS phone_control_live ON phone_controls(account) WHERE released IS NULL;
CREATE INDEX IF NOT EXISTS phone_control_revision ON phone_controls(account,revision);
""" + phone_scope.SCHEMA
BLOCKED = "手机正在人工接管，账号自动操作已暂停"
CHANGED = "手机接管后原写入许可已失效，请重新核对"
READ_CHANGED = "手机接管后原读取请求已失效，请重新发起读取"


def held(db, account, prefix="directory."):
    return bool(db.execute(f"""SELECT 1 FROM {prefix}phone_controls c JOIN {prefix}phone_control_slots s
                           ON c.revision=s.revision WHERE s.slot=? AND c.released IS NULL LIMIT 1""",
                           (account,)).fetchone())


def revision(store, db):
    if not store.workspace:
        return 0
    from .web_control import scope_account
    return phone_scope.last_revision(db, scope_account(store, db))


def stamp(store, db, payload, *, writing=False):
    """Fence queued work even if no worker poll occurs until after release."""
    from .web_control import stamp as web_stamp
    payload = web_stamp(store, db, payload)
    version = revision(store, db)
    if version:
        from .web_control import scope_account
        account = scope_account(store, db)
        if held(db, account):
            raise ValueError(BLOCKED)
        if writing:
            _require_login(db, account, payload)
        return {**payload, "phone_revision": version}
    return payload


def stale(store, db, payload):
    value = payload.get("phone_revision", 0)
    return type(value) is not int or value != revision(store, db)


def check_permission(store, db, payload):
    """A device hand-back cannot attest to a platform login."""
    from .web_control import scope_account
    account = scope_account(store, db)
    if held(db, account) or stale(store, db, payload):
        raise ValueError(CHANGED)
    if payload.get("phone_revision"):
        _require_login(db, account, payload)


def _require_login(db, account, payload):
    # The slot used for this write must have seen its own login after all
    # overlapping handovers ended, regardless of the order they started.
    row = db.execute(
        """SELECT l.record,(SELECT max(c.released) FROM directory.phone_controls c
           JOIN directory.phone_control_slots s ON s.revision=c.revision WHERE s.slot=l.account_id) AS released
           FROM directory.account_logins l WHERE l.account_id=? AND l.platform=?""",
        (account, payload.get("platform", "xiaohongshu")),
    ).fetchone()
    login = json.loads(row["record"]) if row and row["record"] else {}
    if (login.get("state") != "logged_in" or not login.get("account_id")
            or login["account_id"] != payload.get("account_id")
            or not row["released"] or not row["released"] < login.get("checked", 0) <= time.time()):
        raise ValueError("手机接管已结束，请先在运营平台重新检查对应账号的登录状态")


def _state(db, revision, epoch, prefix=""):
    now = time.time()
    if phone_scope.draining(db, revision, prefix, now):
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
        old = db.execute("SELECT * FROM directory.phone_controls WHERE id=?", (body["id"],)).fetchone()
        if old:
            if old["released"] is not None:
                return "released"
            if old["account"] != account or old["epoch"] != body["epoch"]:
                raise ValueError("接管记录不属于当前账号")
            return _state(db, old["revision"], body["epoch"], "directory.")
        slots = phone_scope.candidates(db, account)
        if any(account_state(db, slot)["held"] for slot in slots):
            return "occupied"
        takeover(store, db, account)
        suspend(db, account, "directory.")
        key = db.execute("INSERT INTO directory.phone_controls(id,account,epoch,started) VALUES (?,?,?,?)",
                         (body["id"], account, body["epoch"], time.time())).lastrowid
        phone_scope.refresh(db)
        return _state(db, key, body["epoch"], "directory.")


def _inspect(directory, identity, release):
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE" if release else "BEGIN")
        row = db.execute("SELECT * FROM phone_controls WHERE id=?", (identity,)).fetchone()
        if not row:
            if not release:
                return "unconfirmed"
            # The acquire POST may still be in flight after an IPC/network timeout.
            db.execute("INSERT INTO phone_controls(id,released) VALUES (?,?)", (identity, time.time()))
            return "released"
        if row["released"] is not None:
            return "released"
        state = _state(db, row["revision"], row["epoch"])
        if not release or state == "waiting":
            return state
        from .message_review import hand_back
        hand_back(db, row["revision"])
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

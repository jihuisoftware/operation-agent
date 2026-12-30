"""Negotiate read-only execution on the existing account heartbeat.

A worker identifies a browser window, not a physical Android device. Server-issued
endpoint generations fence reconnects; no client-supplied surface grants a capability.
"""
import json
import time
import uuid

from ..worker_heartbeat import HEARTBEAT_SECONDS
from . import phone_metrics, publication_metrics

DIRECTORY_SCHEMA = phone_metrics.SCHEMA + """
CREATE TABLE IF NOT EXISTS read_endpoints(
    id TEXT PRIMARY KEY, account TEXT NOT NULL, worker TEXT NOT NULL,
    business TEXT NOT NULL, epoch INTEGER NOT NULL, generation INTEGER NOT NULL,
    ready INTEGER NOT NULL, seen REAL NOT NULL, UNIQUE(account, worker));
CREATE INDEX IF NOT EXISTS read_endpoint_seen ON read_endpoints(seen);
"""

TOPIC_SCHEMA = publication_metrics.SCHEMA + """
CREATE INDEX IF NOT EXISTS commands_running ON commands(id) WHERE state='running';
CREATE TABLE IF NOT EXISTS read_attempts(
    command_id TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, endpoint_id TEXT NOT NULL,
    generation INTEGER NOT NULL, epoch INTEGER NOT NULL, account TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS read_attempt_remove AFTER DELETE ON commands BEGIN
    DELETE FROM read_attempts WHERE command_id=OLD.id; END;
"""


def register(db, account, worker, business, epoch, *, ready):
    """Called under the directory poll transaction, once per window, not per topic."""
    now = time.time()
    row = db.execute("SELECT * FROM read_endpoints WHERE account=? AND worker=?", (account, worker)).fetchone()
    if row is None:
        # Attempt identity survives pruning. A returning worker gets a new random id.
        db.execute("DELETE FROM read_endpoints WHERE seen<?", (now - 86400,))
        identity, generation = uuid.uuid4().hex, 1
        db.execute("INSERT INTO read_endpoints VALUES (?,?,?,?,?,?,?,?)",
                   (identity, account, worker, business, epoch, generation, int(ready), now))
    else:
        identity, generation = row["id"], row["generation"]
        if (row["epoch"] != epoch or row["business"] != business or row["ready"] != ready
                or row["seen"] <= now - HEARTBEAT_SECONDS or row["seen"] > now):
            generation += 1
        db.execute("UPDATE read_endpoints SET generation=?,business=?,epoch=?,ready=?,seen=? WHERE id=?",
                   (generation, business, epoch, int(ready), now, identity))
    return {"id": identity, "generation": generation, "ready": ready}


def suspend(db, account, prefix):
    # Even a short manual takeover between two heartbeats invalidates the prior read.
    db.execute(f"UPDATE {prefix}read_endpoints SET ready=0,generation=generation+1 WHERE account=? AND ready=1",
               (account,))


def _current(store, db, worker, endpoint_id, generation):
    now = time.time()
    return db.execute(
        """SELECT 1 FROM directory.read_endpoints e
           JOIN directory.businesses b ON b.id=e.business AND b.account=e.account
           WHERE e.id=? AND e.generation=? AND e.worker=? AND e.account=? AND e.business=?
           AND e.epoch=? AND e.ready=1 AND e.seen>? AND e.seen<=?""",
        (endpoint_id, generation, worker, store.scope["account"], store.scope["business_id"],
         store.scope["run_epoch"], now - HEARTBEAT_SECONDS, now),
    ).fetchone() is not None


def issue(store, db, worker, command, endpoint):
    if endpoint is None:
        if db.execute("SELECT 1 FROM directory.read_endpoints WHERE account=? AND worker=?",
                      (store.scope["account"], worker)).fetchone():
            raise ValueError("当前窗口须使用已协商的只读终端协议")
        return None
    if not _current(store, db, worker, endpoint["id"], endpoint["generation"]):
        raise ValueError("读取终端已变化，请重新连接")
    identity = uuid.uuid4().hex
    db.execute("INSERT INTO read_attempts VALUES (?,?,?,?,?,?)",
               (command, identity, endpoint["id"], endpoint["generation"], store.scope["run_epoch"], store.scope["account"]))
    return {"id": identity, "endpoint_id": endpoint["id"], "generation": endpoint["generation"]}


def _matches(attempt, supplied):
    return (isinstance(supplied, dict) and type(supplied.get("generation")) is int
            and supplied == {k: attempt[k] for k in ("id", "endpoint_id", "generation")})


def owns_attempt(store, db, attempt, worker):
    if not _current(store, db, worker, attempt["endpoint_id"], attempt["generation"]):
        return False
    return db.execute(
        """SELECT 1 FROM directory.account_leases
           WHERE account_id=? AND topic_id=? AND worker=? AND command_id=? AND expires>?""",
        (attempt["account"], store.scope["id"], worker, attempt["command_id"], time.time()),
    ).fetchone() is not None


def validate_read(store, db, command, payload, policy, version):
    if payload.get("readonly_inventory") == publication_metrics.INVENTORY:
        return publication_metrics.validate(store, db, command, payload, version, policy)
    from .xhs_read import validate_binding
    return validate_binding(store, db, payload, policy, version)


def _problem(store, db, attempt):
    from ..business_run import active

    if not active(store, db) or not owns_attempt(store, db, attempt, attempt["worker"]):
        return "READ_SESSION_ENDED", "只读终端已断开或被接管，请重新发起读取"
    current = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    try:
        validate_read(store, db, attempt["command_id"], json.loads(attempt["payload"]),
                      json.loads(current["data"]), current["version"])
    except ValueError as exc:
        return "COLLECTION_CHANGED", str(exc)
    return None


def _running(db, command):
    return db.execute(
        """SELECT a.*, c.worker, c.payload FROM commands c JOIN read_attempts a ON a.command_id=c.id
           WHERE c.state='running' AND c.kind='account' AND c.action_id IS NULL
           AND (? IS NULL OR c.id=?) LIMIT 1""", (command, command)
    ).fetchone()


def retire_disconnected(store, db, command=None):
    """A waiting caller can detect loss even if no window ever polls again."""
    from ..store import encoded
    from ..workspace_execution import release_account

    row = _running(db, command)
    if not row or row["epoch"] > store.scope["run_epoch"]:
        return False
    problem = _problem(store, db, row)
    if not problem:
        return False
    if not db.in_transaction:
        # Never upgrade an unlocked observation into a write without rechecking it.
        db.execute("BEGIN IMMEDIATE")
        return retire_disconnected(store, db, row["command_id"])
    code, error = problem
    db.execute("UPDATE commands SET state='done',result=? WHERE id=? AND state='running'",
               (encoded({"state": "blocked", "error_code": code, "error": error,
                         "submitted": False, "dispatch_state": "read_only"}), row["command_id"]))
    release_account(store, db, row["command_id"], row["worker"])
    return True


def retire_offline_check(store, db, worker, endpoint):
    """A replacement window can settle an abandoned check, including a legacy one.

    Unlike inventory reads these commands have no endpoint generation. Require
    loss of the previous worker heartbeat AND a live replacement under the
    account claim lock. Never infer anything about an external submission.
    """
    from ..store import encoded
    from ..worker_heartbeat import connected
    from ..workspace_execution import release_account
    from .intents import intent_of

    row = db.execute(
        """SELECT c.* FROM directory.account_leases l JOIN commands c
           ON c.id=l.command_id AND c.worker=l.worker
           WHERE l.account_id=? AND l.topic_id=? AND l.expires>? AND l.worker!=?
             AND c.state='running' AND c.action_id IS NULL AND c.kind IN ('account','verify','message_review')
             AND NOT EXISTS (SELECT 1 FROM directory.principal_leases p WHERE p.command_id=c.id)""",
        (store.scope["account"], store.scope["id"], time.time(), worker),
    ).fetchone()
    if not row or connected(db, row["worker"]):
        return
    payload = json.loads(row["payload"])
    intent = intent_of(row["kind"], payload)
    if not intent or intent.name not in ("account.check", "action.verify", "message.verify"):
        return
    if not _current(store, db, worker, endpoint["id"], endpoint["generation"]):
        return
    result = {"state": "blocked", "submitted": False, "dispatch_state": "read_only",
              "error_code": "READ_SESSION_ENDED", "error": "原窗口已断开，本次只读检查未取得结果"}
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (encoded(result), row["id"]))
    if row["kind"] == "verify":
        from ..review_queue import disconnected
        disconnected(db, row["id"], payload)
    elif row["kind"] == "message_review":
        from ..message_review import accept_receipt
        # Settle only the read. Preserve previously verified steps, and keep
        # phone ownership until a fresh comparison or an operator decision.
        accept_receipt(store, db, row, result)
    release_account(store, db, row["id"], row["worker"])


def _check_failure(result):
    if (result.get("state") != "blocked" or result.get("submitted") is not False
            or not isinstance(result.get("error"), str) or not result["error"]
            or result.get("dispatch_state", "not_started") not in ("read_only", "not_started")
            or result.keys() & {"observation", "urls", "url", "text", "title", "ready", "publication",
                                "account_id", "counts", "observed_at", "note_id"}):
        raise ValueError("只读中断不能同时包含提交状态或采集结果")


def prepare_interruption(store, db, command, result):
    # Power journals may be replayed after reconnect. They can only close a
    # specific command as blocked, never supply observations or report a write.
    if db.execute("SELECT 1 FROM read_attempts WHERE command_id=?", (command,)).fetchone():
        _check_failure(result)
        return retire_disconnected(store, db, command)
    return False


def check_receipt(store, db, command, worker, supplied, result, *, interruption=False):
    attempt = db.execute(
        """SELECT a.*, c.worker, c.payload, c.state FROM read_attempts a
           JOIN commands c ON c.id=a.command_id WHERE a.command_id=?""", (command,)
    ).fetchone()
    if not attempt:
        if supplied is not None:
            raise ValueError("任务未分配该读取凭据")
        return
    if worker != attempt["worker"] or (not interruption and not _matches(attempt, supplied)):
        raise ValueError("读取回执与执行尝试不匹配")
    if attempt["state"] == "done":
        # Store compares the entire terminal receipt before accepting a replay.
        return
    if attempt["state"] != "running" or _problem(store, db, attempt):
        raise ValueError("读取终端已过期或业务已变化")
    if interruption or "error" in result or "error_code" in result:
        _check_failure(result)
        return
    payload = json.loads(attempt["payload"])
    if payload["readonly_inventory"] == publication_metrics.INVENTORY:
        publication_metrics.accept(db, command, payload, result)
    else:
        _check_content(payload, result)


def _check_content(payload, result):
    from .search import SearchRequest
    from .xhs_read import note_link, search_results

    if result.get("account_id") != payload["account_id"]:
        raise ValueError("读取结果的账号不匹配")
    if "peer_images" in result:
        from ..peer_visual import validate_urls
        if not payload.get("study_images") or payload.get("operation") != "read" or result.get("state") == "unavailable":
            raise ValueError("未授权读取研究图片")
        validate_urls(result["peer_images"])
        result = {key: value for key, value in result.items() if key != "peer_images"}
    if payload["operation"] == "search":
        request = SearchRequest(payload["keyword"], payload.get("limit", 1))
        fields = {"ready", "urls", "account_id", "observation"}
        if payload.get("readonly_inventory") == "xiaohongshu_peers":
            from ..peer_study import ranked_samples
            ranked_samples(request, result)
            fields.add("samples")
        if (result.keys() - fields
                or result.get("ready") is not True or not isinstance(result.get("observation"), dict)):
            raise ValueError("缺少只读搜索来源或包含无关内容")
        search_results(request, result)
    elif result.get("state") == "unavailable":
        if result.keys() - {"state", "reason", "account_id", "code"} or result.get("code") != "NOTE_UNAVAILABLE":
            raise ValueError("无法访问的笔记不能附带采集内容")
    elif (result.keys() - {"ready", "title", "text", "url", "account_id"} or result.get("ready") is not True
          or not isinstance(result.get("text"), str) or not result["text"].strip()
          or not isinstance(result.get("title", ""), str) or note_link(result.get("url"))[0] != note_link(payload["url"])[0]):
        raise ValueError("回执与请求笔记不匹配")


def current_window(store, db, worker):
    """Bind a foreground lesson to an already negotiated account window."""
    row = db.execute("SELECT id,generation FROM directory.read_endpoints WHERE account=? AND worker=?",
                     (store.scope["account"], worker)).fetchone()
    if not row or not _current(store, db, worker, row["id"], row["generation"]):
        raise ValueError("请等待运营窗口连接并结束人工接管后再试")
    return dict(row)

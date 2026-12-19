"""Single-consumption grants for negotiated Desktop writes, under the claim transaction."""
import json
import time
import uuid

from ..worker_heartbeat import HEARTBEAT_SECONDS

DIRECTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS principal_leases(
 fence INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, principal TEXT NOT NULL,
 account TEXT NOT NULL, topic TEXT NOT NULL, worker TEXT NOT NULL, command_id TEXT NOT NULL,
 expires REAL NOT NULL, UNIQUE(platform,principal));
CREATE INDEX IF NOT EXISTS principal_command ON principal_leases(topic,worker,command_id);
CREATE TABLE IF NOT EXISTS write_clients(endpoint TEXT PRIMARY KEY REFERENCES read_endpoints(id) ON DELETE CASCADE);
"""

TOPIC_SCHEMA = """
CREATE TABLE IF NOT EXISTS write_attempts(
 command_id TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, endpoint_id TEXT NOT NULL,
 generation INTEGER NOT NULL, fence INTEGER NOT NULL, epoch INTEGER NOT NULL,
 account TEXT NOT NULL, platform TEXT NOT NULL, principal TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS write_permits(
 attempt TEXT NOT NULL, operation TEXT NOT NULL, permit TEXT UNIQUE NOT NULL,
 consumed REAL NOT NULL, expires REAL NOT NULL, PRIMARY KEY(attempt,operation));
CREATE TABLE IF NOT EXISTS write_receipts(
 attempt TEXT NOT NULL, digest TEXT NOT NULL, outcome TEXT NOT NULL,
 received REAL NOT NULL, PRIMARY KEY(attempt,digest));
CREATE TRIGGER IF NOT EXISTS write_attempt_remove AFTER DELETE ON commands BEGIN
 DELETE FROM write_receipts WHERE attempt IN (SELECT id FROM write_attempts WHERE command_id=OLD.id);
 DELETE FROM write_permits WHERE attempt IN (SELECT id FROM write_attempts WHERE command_id=OLD.id);
 DELETE FROM write_attempts WHERE command_id=OLD.id; END;
"""
REPLAY = "此步骤已取得过提交许可，请核对原动作，禁止再次提交"
STALE = "写入终端、账号或执行尝试已变化，不能继续提交"


def negotiate(db, endpoint, version):
    if version is not None:
        db.execute("INSERT OR IGNORE INTO write_clients VALUES (?)", (endpoint["id"],))
        return {**endpoint, "write_protocol": version}
    return endpoint


def busy_reason(directory, account, worker):
    with directory.connection() as db:
        lease = db.execute("SELECT worker FROM account_leases WHERE account_id=? AND expires>?",
                           (account, time.time())).fetchone()
        if lease and lease["worker"] != worker:
            return "该账号由其他终端占用，等待原任务结束"
        if db.execute("""SELECT 1 FROM principal_leases l JOIN accounts a ON a.identity=l.principal
                      WHERE a.id=? AND l.platform='xiaohongshu' AND l.worker!=? AND l.expires>?""",
                      (account, worker, time.time())).fetchone():
            return "该平台实际账号由其他终端占用，等待原任务结束"
    return ""


def available(store, db, worker, endpoint, intent, payload):
    if not store.workspace or not intent.may_submit:
        return True
    if not endpoint or endpoint.get("write_protocol") != 1:
        if db.execute("""SELECT 1 FROM directory.write_clients w JOIN directory.read_endpoints e
                      ON w.endpoint=e.id WHERE e.account=? AND e.worker=?""",
                      (store.scope["account"], worker)).fetchone():
            raise ValueError("当前窗口须使用已协商的写入协议")
    return not db.execute("SELECT 1 FROM directory.principal_leases WHERE platform=? AND principal=? AND expires>?",
                          (payload.get("platform", "xiaohongshu"), payload.get("account_id"), time.time())).fetchone()


def _proof(row):
    return {key: row[key] for key in ("id", "endpoint_id", "generation", "fence")}


def issue(store, db, worker, command, endpoint):
    from .endpoints import current_window

    payload = command["payload"]
    principal = payload.get("account_id")
    platform = payload.get("platform", "xiaohongshu")
    negotiated = endpoint and endpoint.get("write_protocol") == 1
    if not isinstance(principal, str) or not principal.strip() or not isinstance(platform, str):
        if negotiated:
            raise ValueError("未确认平台实际账号，不能分配写入任务")
        return
    fence = reserve(store, db, worker, command, platform, principal)
    if not negotiated:
        return
    window = current_window(store, db, worker)
    if window["id"] != endpoint["id"] or window["generation"] != endpoint["generation"]:
        raise ValueError(STALE)
    command["write_attempt"] = create_attempt(store, db, command, platform, principal, window, fence)


def reserve(store, db, worker, command, platform, principal):
    db.execute("DELETE FROM directory.principal_leases WHERE platform=? AND principal=? AND expires<=?",
               (platform, principal, time.time()))
    lease = db.execute("""INSERT OR IGNORE INTO directory.principal_leases
                       (platform,principal,account,topic,worker,command_id,expires) VALUES (?,?,?,?,?,?,?)""",
                       (platform, principal, store.scope["account"], store.scope["id"], worker,
                        command["id"], command["expires"]))
    if not lease.rowcount:
        raise ValueError("该平台实际账号由其他终端占用，等待原任务结束")
    return lease.lastrowid


def create_attempt(store, db, command, platform, principal, window, fence):
    attempt = {"id": uuid.uuid4().hex, "endpoint_id": window["id"], "generation": window["generation"], "fence": fence}
    db.execute("INSERT INTO write_attempts VALUES (?,?,?,?,?,?,?,?,?)",
               (command["id"], attempt["id"], window["id"], window["generation"], fence,
                store.scope["run_epoch"], store.scope["account"], platform, principal))
    return attempt


def _matches(attempt, supplied):
    return (isinstance(supplied, dict) and type(supplied.get("generation")) is int
            and type(supplied.get("fence")) is int and supplied == _proof(attempt))


def require_current(store, db, worker, attempt):
    from .endpoints import owns_attempt
    if attempt["epoch"] != store.scope["run_epoch"] or not owns_attempt(store, db, attempt, worker):
        raise ValueError(STALE)
    if not db.execute("""SELECT 1 FROM directory.principal_leases WHERE fence=? AND topic=? AND worker=?
                       AND account=? AND command_id=? AND platform=? AND principal=? AND expires>?""",
                      (attempt["fence"], store.scope["id"], worker, attempt["account"], attempt["command_id"],
                       attempt["platform"], attempt["principal"], time.time())).fetchone():
        raise ValueError(STALE)


def _check_assets(store, db, payload):
    """Check both consent ledgers in the permit transaction, including the mirror update gap."""
    snapshot = db.execute("SELECT data FROM objects WHERE id=? AND kind='publication_snapshot'",
                          (payload.get("snapshot_id"),)).fetchone()
    if not snapshot:
        raise ValueError("未找到原审核快照，已停止发布")
    frozen = json.loads(snapshot[0])
    if frozen["account_id"] != payload["account_id"] or frozen["content"] != payload["content"]:
        raise ValueError("账号或稿件与审核快照不一致")
    for asset in frozen["assets"]:
        row = db.execute("""SELECT o.data,r.data FROM objects o JOIN directory.resources r
                          ON r.id=o.id AND r.kind=o.kind AND r.business_id=?
                          WHERE o.id=? AND o.kind='asset'""", (store.scope["business_id"], asset["id"])).fetchone()
        if not row or not all(_approved_image(image, asset["id"]) for image in
                              (asset, json.loads(row[0]), json.loads(row[1]))):
            raise ValueError("图片已撤回、缺失或版本变化，请重新审核")


def _approved_image(image, identity):
    return image.get("authorized") is True and not image.get("revoked") and image.get("sha256") == identity


def _admission(store, db, command, payload):
    from ..assistant_settings import compatible
    from ..batch_cancellation import payload_cancelled
    from ..execution_pause import dispatch_block
    from ..web_control import block_reason
    from ..publication_dispatch import check
    from ..browser_evidence import check_publish_step
    version, data = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = json.loads(data)
    if (not policy["enabled"] or policy["paused"] or not compatible(db, payload.get("policy_version"), version)
            or block_reason(db) or payload_cancelled(db, command) or dispatch_block(store, db)):
        raise ValueError("计划、授权或账号状态已变化，不能继续提交")
    if command["action_id"]:
        from ..debug_authorization import dispatch_problem
        action = db.execute("SELECT state FROM actions WHERE id=?", (command["action_id"],)).fetchone()
        if not action or action["state"] != "executing":
            raise ValueError("原动作已变更，不能继续提交")
        problem = dispatch_problem(store, db, payload, version, policy)
        if problem:
            raise ValueError(problem)
    if command["kind"] == "publish":
        check(store, db, command)
        check_publish_step(store, db, command, payload)
        _check_assets(store, db, payload)


def _operation(command, payload, intent, step):
    if command["kind"] != "message_review":
        if step is not None:
            raise ValueError("普通写入不接受额外提交步骤")
        return intent.name
    if (step not in ("like", "reply", "follow") or step not in payload["proposal"]["actions"]
            or step in payload.get("previously_verified", {})):
        raise ValueError("通知提交步骤不属于当前授权或已经核验")
    return step


def consume(store, db, command, worker, intent, payload, supplied, step):
    attempt = db.execute("SELECT * FROM write_attempts WHERE command_id=?", (command["id"],)).fetchone()
    if not attempt:
        if supplied is not None:
            raise ValueError(STALE)
        return None
    if (not _matches(attempt, supplied) or attempt["platform"] != payload.get("platform", "xiaohongshu")
            or attempt["principal"] != payload.get("account_id")):
        raise ValueError(STALE)
    operation = _operation(command, payload, intent, step)
    require_current(store, db, worker, attempt)
    _admission(store, db, command, payload)
    return grant(db, attempt, operation, command["expires"])


def grant(db, attempt, operation, deadline):
    now = time.time()
    expires = min(now + min(10, HEARTBEAT_SECONDS), deadline)
    if expires <= now:
        raise ValueError(STALE)
    permit = uuid.uuid4().hex
    if not db.execute("INSERT OR IGNORE INTO write_permits VALUES (?,?,?,?,?)",
                      (attempt["id"], operation, permit, now, expires)).rowcount:
        raise ValueError(REPLAY)
    return {"id": permit, "attempt_id": attempt["id"], "operation": operation,
            "fence": attempt["fence"], "expires": expires}


def _publication(result):
    from ..publication_status import normalize
    from .xhs_read import note_link

    if result["state"] not in ("published", "confirmed"):
        return result
    if not result.get("publication"):
        return {**result, "state": "submitted"}
    result = normalize({**result, "state": "published"})
    if result["state"] == "published":
        canonical, _ = note_link(result.get("url"))
        if canonical.rsplit("/", 1)[1] != result.get("note_id"):
            raise ValueError("发布回执中的笔记编号与链接不一致，请核对原动作")
        result["url"] = canonical
    return result


def guarded_result(db, command, worker, supplied, result, interruption):
    """Endpoint expiry denies new clicks, but must not discard original delivery evidence."""
    attempt = db.execute("""SELECT a.*,c.worker,c.kind FROM write_attempts a
                          JOIN commands c ON c.id=a.command_id WHERE a.command_id=?""", (command,)).fetchone()
    if not attempt:
        if supplied is not None:
            raise ValueError(STALE)
        return result
    if worker != attempt["worker"] or (not interruption and not _matches(attempt, supplied)):
        raise ValueError(STALE)
    if result.get("state") not in ("cancelled", "blocked", "failed", "unknown", "submitted", "confirmed", "published"):
        raise ValueError("写入结果状态无效")
    armed = db.execute("SELECT 1 FROM write_permits WHERE attempt=?", (attempt["id"],)).fetchone()
    if not armed and attempt["kind"] == "publish" and result.get("state") in ("submitted", "published", "confirmed"):
        raise ValueError("尚未取得发布许可，不能登记发布成功")
    if result.get("account_id") and result["account_id"] != attempt["principal"]:
        raise ValueError(STALE)
    if attempt["kind"] == "publish":
        result = _publication(result)
    if armed and result.get("state") in ("cancelled", "blocked", "failed", "unknown"):
        result = {**result, "state": "unknown", "submitted": True, "dispatch_state": "submission_started"}
    if not record_receipt(db, attempt["id"], result):
        return None
    return result


def record_receipt(db, attempt, result):
    from ..review_queue import fingerprint
    return db.execute("INSERT OR IGNORE INTO write_receipts VALUES (?,?,?,?)",
                      (attempt, fingerprint(result), result.get("state", "unknown"), time.time())).rowcount


def history(db, action_id):
    """Operator-facing facts omit transferable credentials, worker identities and message bodies."""
    rows = db.execute("""SELECT a.id,a.generation,a.fence FROM write_attempts a
                      JOIN commands c ON c.id=a.command_id
                      WHERE c.action_id=? ORDER BY a.fence DESC LIMIT 10""", (action_id,)).fetchall()
    return [{"generation": row["generation"], "fence": row["fence"],
             "permits": [dict(p) for p in db.execute(
                 "SELECT operation,consumed FROM write_permits WHERE attempt=? ORDER BY consumed", (row["id"],))],
             "receipts": [dict(r) for r in db.execute(
                 "SELECT outcome,received FROM write_receipts WHERE attempt=? ORDER BY received", (row["id"],))]}
            for row in rows]

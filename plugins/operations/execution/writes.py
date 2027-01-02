"""Bind Desktop submissions to their original lease, including older clients."""
import json
import time
import uuid

from . import comment_receipts

from ..worker_heartbeat import HEARTBEAT_SECONDS

DIRECTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS principal_leases(
 fence INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, principal TEXT NOT NULL,
 account TEXT NOT NULL, topic TEXT NOT NULL, worker TEXT NOT NULL, command_id TEXT NOT NULL,
 expires REAL NOT NULL, UNIQUE(platform,principal));
CREATE INDEX IF NOT EXISTS principal_command ON principal_leases(topic,worker,command_id);
-- Retire authority without releasing the lease: a previous submit may still be draining.
CREATE TABLE IF NOT EXISTS invalid_write_leases(fence INTEGER PRIMARY KEY);
CREATE TRIGGER IF NOT EXISTS invalidate_writer_login AFTER INSERT ON account_logins
WHEN json_extract(NEW.record,'$.state') IN ('logged_in','logged_out','verification') BEGIN
 INSERT OR IGNORE INTO invalid_write_leases
 SELECT fence FROM principal_leases WHERE account=NEW.account_id AND platform=NEW.platform
 AND (json_extract(NEW.record,'$.state')!='logged_in'
      OR principal IS NOT json_extract(NEW.record,'$.account_id'));
END;
CREATE TRIGGER IF NOT EXISTS invalidate_writer_takeover AFTER UPDATE OF held,conflict ON accounts
WHEN NEW.held=1 OR NEW.conflict!='' BEGIN
 INSERT OR IGNORE INTO invalid_write_leases SELECT fence FROM principal_leases WHERE account=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS forget_invalid_writer AFTER DELETE ON principal_leases BEGIN
 DELETE FROM invalid_write_leases WHERE fence=OLD.fence;
END;
CREATE TABLE IF NOT EXISTS write_clients(endpoint TEXT PRIMARY KEY REFERENCES read_endpoints(id) ON DELETE CASCADE);
"""

TOPIC_SCHEMA = comment_receipts.SCHEMA + """
CREATE INDEX IF NOT EXISTS site_reply_sources ON commands(
 json_extract(payload,'$.site_delivery.native'),json_extract(payload,'$.account_id'))
 WHERE kind='message_review' AND json_extract(payload,'$.source')='site_reply'
 AND json_extract(payload,'$.verify_only')=0;
CREATE TABLE IF NOT EXISTS legacy_write_claims(
 command_id TEXT PRIMARY KEY, fence INTEGER NOT NULL, consumed INTEGER NOT NULL DEFAULT 0);
CREATE TRIGGER IF NOT EXISTS legacy_write_remove AFTER DELETE ON commands BEGIN
 DELETE FROM legacy_write_claims WHERE command_id=OLD.id;
END;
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


def _notification_owner(db, account, lease, owner):
    from ..message_review import SOURCES
    from ..message_storage import exists

    if not exists(db, "inbound_messages"):
        return False
    # The shared inbox can move to another topic or be handed back between
    # the command lookup and this snapshot. Never expose a stale reference.
    return db.execute("""SELECT 1 FROM inbound_messages m JOIN principal_leases p
                         ON p.account=m.slot AND p.topic=m.topic AND p.principal=m.account
                         WHERE m.id=? AND m.topic=? AND m.slot=? AND m.action_id=''
                           AND m.status='review_queued'
                           AND json_extract(m.history,'$[#-1].command')=p.command_id
                           AND ((m.kind IN (SELECT value FROM json_each(?))
                             AND p.platform=CASE WHEN m.kind LIKE 'zhihu:%' THEN 'zhihu' ELSE 'xiaohongshu' END)
                             OR (m.kind=p.platform||':reply' AND json_extract(m.history,'$[#-1].event')='site_send'))
                           AND p.command_id=? AND p.worker=? AND p.expires>?""",
                      (owner["message_id"], owner["scope"]["topic_id"], account,
                       json.dumps(SOURCES), lease["command_id"], lease["worker"], time.time())).fetchone() is not None


def _visible_owner(directory, db, account, endpoint, owner, lease):
    from ..business_run import current

    if not owner or not endpoint or not endpoint["ready"]:
        return False
    scope = owner["scope"]
    if current(directory, db) != (scope["business_id"], owner["epoch"]):
        return False
    if owner["kind"] == "notification" and not _notification_owner(db, account, lease, owner):
        return False
    now = time.time()
    return db.execute("""SELECT 1 FROM topics t JOIN businesses b ON b.id=t.business_id
                         JOIN read_endpoints e ON e.business=b.id AND e.account=b.account
                         WHERE t.id=? AND b.id=? AND b.account=? AND t.archived=0 AND b.archived=0
                           AND b.paused=0 AND e.id=? AND e.generation=? AND e.epoch=? AND e.ready=1
                           AND e.seen>? AND e.seen<=?""",
                      (scope["topic_id"], scope["business_id"], account, endpoint["id"],
                       endpoint["generation"], owner["epoch"], now - HEARTBEAT_SECONDS, now)).fetchone() is not None


def busy_status(directory, db, account, worker, endpoint, writers):
    lease = db.execute("SELECT worker,topic_id,command_id FROM account_leases WHERE account_id=? AND expires>?",
                       (account, time.time())).fetchone()
    if lease and lease["worker"] != worker:
        result = {"write_block": "该账号由其他终端占用，等待原任务结束"}
        # Recheck the exact lease in the final directory snapshot, after all
        # topic transactions. A write may have settled or moved in between.
        owner = writers.get((lease["topic_id"], lease["worker"], lease["command_id"]))
        if _visible_owner(directory, db, account, endpoint, owner, lease):
            result["write_owner"] = owner
        return result
    if db.execute("""SELECT 1 FROM principal_leases l JOIN accounts a ON a.identity=l.principal
                  WHERE a.id=? AND l.platform='xiaohongshu' AND l.worker!=? AND l.expires>?""",
                  (account, worker, time.time())).fetchone():
        return {"write_block": "该平台实际账号由其他终端占用，等待原任务结束"}
    return {"write_block": ""}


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
    if payload.get("source") == "site_reply" and platform.startswith("manual-"):
        # This worker records the actual grant in the permit transaction.
        db.execute("DELETE FROM directory.site_reply_imports WHERE topic=? AND command=?",
                   (store.scope["id"], command["id"]))
    if not negotiated:
        db.execute("INSERT INTO legacy_write_claims(command_id,fence) VALUES (?,?)", (command["id"], fence))
        return
    window = current_window(store, db, worker)
    if window["id"] != endpoint["id"] or window["generation"] != endpoint["generation"]:
        raise ValueError(STALE)
    command["write_attempt"] = create_attempt(store, db, command, platform, principal, window, fence)
    if command["kind"] == "interact" and payload.get("kind") == "comment" and platform == "xiaohongshu":
        command["comment_protocol"] = 1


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


def _require_principal(store, db, worker, fence, command, platform, principal):
    if not db.execute("""SELECT 1 FROM directory.principal_leases WHERE fence=? AND topic=? AND worker=?
                       AND account=? AND command_id=? AND platform=? AND principal=? AND expires>?
                       AND fence NOT IN (SELECT fence FROM directory.invalid_write_leases)""",
                      (fence, store.scope["id"], worker, store.scope["account"], command,
                       platform, principal, time.time())).fetchone():
        raise ValueError(STALE)


def require_current(store, db, worker, attempt):
    from .endpoints import owns_attempt
    if attempt["epoch"] != store.scope["run_epoch"] or not owns_attempt(store, db, attempt, worker):
        raise ValueError(STALE)
    _require_principal(store, db, worker, attempt["fence"], attempt["command_id"],
                       attempt["platform"], attempt["principal"])


def _admission(store, db, command, payload):
    from ..assistant_settings import compatible
    from .layout_holds import require_available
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
        require_available(db, payload.get("kind", command["kind"]))
        action = db.execute("SELECT state FROM actions WHERE id=?", (command["action_id"],)).fetchone()
        if not action or action["state"] != "executing":
            raise ValueError("原动作已变更，不能继续提交")
        problem = dispatch_problem(store, db, payload, version, policy)
        if problem:
            raise ValueError(problem)
    if command["kind"] == "publish":
        check(store, db, command)
        check_publish_step(store, db, command, payload)


def _operation(command, payload, intent, step):
    if command["kind"] == "site_publish" and step == "prepare":
        return "site.prepare"
    if command["kind"] != "message_review":
        if step is not None:
            raise ValueError("普通写入不接受额外提交步骤")
        return intent.name
    if (step not in ("like", "reply", "follow") or step not in payload["proposal"]["actions"]
            or step in payload.get("previously_verified", {})):
        raise ValueError("通知提交步骤不属于当前授权或已经核验")
    return step


def _legacy_submit(store, db, command, worker, payload):
    claim = db.execute("SELECT fence FROM legacy_write_claims WHERE command_id=?", (command["id"],)).fetchone()
    if not claim or not db.execute("""SELECT 1 FROM directory.account_leases
        WHERE account_id=? AND topic_id=? AND worker=? AND command_id=? AND expires>?""",
        (store.scope["account"], store.scope["id"], worker, command["id"], time.time())).fetchone():
        raise ValueError(STALE)
    _require_principal(store, db, worker, claim["fence"], command["id"],
                       payload.get("platform", "xiaohongshu"), payload["account_id"])
    _admission(store, db, command, payload)
    # v0.3.0 checks before each remaining notification step but sends no step name.
    # Keep that wire contract, bounded by the original set of approved operations.
    remaining = 1
    if command["kind"] == "message_review":
        remaining = len(set(payload["proposal"]["actions"]) - set(payload.get("previously_verified", {})))
    if not db.execute("UPDATE legacy_write_claims SET consumed=consumed+1 WHERE command_id=? AND consumed<?",
                      (command["id"], remaining)).rowcount:
        raise ValueError(REPLAY)


def consume(store, db, command, worker, intent, payload, supplied, step, *, comment_baseline=None):
    attempt = db.execute("SELECT * FROM write_attempts WHERE command_id=?", (command["id"],)).fetchone()
    if not attempt:
        if supplied is not None or comment_baseline is not None or step is not None:
            raise ValueError(STALE)
        _legacy_submit(store, db, command, worker, payload)
        return None
    if (not _matches(attempt, supplied) or attempt["platform"] != payload.get("platform", "xiaohongshu")
            or attempt["principal"] != payload.get("account_id")):
        raise ValueError(STALE)
    operation = _operation(command, payload, intent, step)
    require_current(store, db, worker, attempt)
    _admission(store, db, command, payload)
    if comment_baseline is not None:
        comment_receipts.bind(db, command, attempt, comment_baseline)
    permit = grant(db, attempt, operation, command["expires"])
    if comment_baseline is not None:
        permit["comment_bound"] = True
    return permit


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


def _uncertain_if_armed(armed, result):
    if armed and result.get("state") in ("cancelled", "blocked", "failed", "unknown"):
        return {**result, "state": "unknown", "submitted": True, "dispatch_state": "submission_started"}
    return result


def guarded_result(store, db, command, worker, supplied, result, interruption):
    """Endpoint expiry denies new clicks, but must not discard original delivery evidence."""
    attempt = db.execute("""SELECT a.*,c.worker,c.kind,json_extract(c.payload,'$.kind') AS subject,
                          CASE WHEN c.kind='message_review' AND json_extract(c.payload,'$.source')='site_reply'
                               THEN c.payload END AS site_request FROM write_attempts a
                          JOIN commands c ON c.id=a.command_id WHERE a.command_id=?""", (command,)).fetchone()
    if not attempt:
        if supplied is not None:
            raise ValueError(STALE)
        armed = db.execute("SELECT 1 FROM legacy_write_claims WHERE command_id=? AND consumed>0", (command,)).fetchone()
        return _uncertain_if_armed(armed, result)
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
    if attempt["kind"] == "site_publish":
        from ..site_publication_receipts import normalize
        payload = json.loads(db.execute("SELECT payload FROM commands WHERE id=?", (command,)).fetchone()[0])
        result = normalize(db,command,payload,result)
    if attempt["site_request"]:
        from ..site_delivery import normalize_receipt
        result = normalize_receipt(db, {"id": command}, json.loads(attempt["site_request"]), result)
    reported_state = result["state"]
    if attempt["kind"] == "interact" and attempt["subject"] == "comment":
        result = comment_receipts.guard(store, db, attempt, armed, result)
        if result is None:
            return None
    result = _uncertain_if_armed(armed, result)
    if not record_receipt(db, attempt["id"], result):
        return None
    if reported_state != "confirmed" and result["state"] == "confirmed":
        result["late_receipt"] = True
    return result


def record_receipt(db, attempt, result):
    from ..review_queue import fingerprint
    return db.execute("INSERT OR IGNORE INTO write_receipts VALUES (?,?,?,?)",
                      (attempt, fingerprint(result), result.get("state", "unknown"), time.time())).rowcount


def history(db, action_id):
    """Operator-facing facts omit transferable credentials, worker identities and message bodies."""
    from .lost_window import STOPPED
    # A worker error code alone is never proof that an operator ended the attempt.
    rows = db.execute("""SELECT a.id,a.generation,a.fence,
                      CASE WHEN c.state='done' AND json_extract(c.result,'$.error_code')=? THEN
                        EXISTS(SELECT 1 FROM events e WHERE e.kind='preparation_stopped'
                              AND json_extract(e.data,'$.command_id')=c.id
                              AND json_extract(e.data,'$.fence')=a.fence)
                      END AS stopped FROM write_attempts a
                      JOIN commands c ON c.id=a.command_id
                      WHERE c.action_id=? ORDER BY a.fence DESC LIMIT 10""", (STOPPED, action_id)).fetchall()
    return [{"generation": row["generation"], "fence": row["fence"],
             **({"operator_stopped": True} if row["stopped"] else {}),
             "permits": [dict(p) for p in db.execute(
                 "SELECT operation,consumed FROM write_permits WHERE attempt=? ORDER BY consumed", (row["id"],))],
             "receipts": [dict(r) for r in db.execute(
                 "SELECT outcome,received FROM write_receipts WHERE attempt=? ORDER BY received", (row["id"],))]}
            for row in rows]


def normalize_readback(store, db, row, result, write_attempt):
    if write_attempt is not None:
        return result
    if row["kind"] == "account" and (payload := json.loads(row["payload"])).get("readonly_inventory") == "site_editor":
        from ..site_inspection import receipt
        normalized = receipt(store, db, payload, result)
    elif row["kind"] == "site_publish":
        from ..site_publication_receipts import readback
        normalized = readback(store, db, row, result)
    elif row["kind"] == "message_review" and (payload := json.loads(row["payload"])).get("source") == "site_reply":
        from ..site_delivery import readback
        normalized = readback(store, db, row, payload, result)
    else:
        return result
    # The stored projection can discard page content or replace a stale
    # result. Compare retries to the wire receipt without keeping a raw copy.
    from ..review_queue import fingerprint
    return {**normalized, "site_readback_digest": fingerprint(result)}

"""One transactional admission path for both topic and account workers."""
import json
import time

from .intents import intent_of
from . import writes


def _next(db, *, login_only, only_read, probe_only, negotiated, site_reply, site_publish, site_editor):
    # An account conflict permits a retry login check, never an inventory read.
    return db.execute(
        """SELECT * FROM commands
           WHERE state='queued'
             AND (?=1 OR coalesce(json_extract(payload,'$.readonly_inventory'),'')!='site_editor')
             AND (?=1 OR kind!='site_publish')
             AND (?=1 OR coalesce(json_extract(payload,'$.source'),'')!='site_reply')
             AND (?=1 OR coalesce(json_extract(payload,'$.readonly_inventory'),'') NOT IN ('xiaohongshu_metrics','xiaohongshu_peers'))
             AND (?=0 OR (kind='account' AND action_id IS NULL
                         AND json_extract(payload,'$.retry_action_id') IS NOT NULL
                         AND json_extract(payload,'$.readonly_inventory') IS NULL))
             AND (?=0 OR kind IN ('account','verify'))
             AND (?=0 OR (kind='account' AND action_id IS NULL
                         AND COALESCE(json_extract(payload,'$.wake_probe'),'') != ''))
           ORDER BY CASE WHEN json_extract(payload,'$.wake_probe') IS NOT NULL THEN 0 ELSE 1 END,
                    rowid LIMIT 1""",
        (int(site_editor), int(site_publish), int(site_reply), int(negotiated), int(login_only), int(only_read), int(probe_only)),
    ).fetchone()


def _refuse(store, db, row, *, error="无法确认任务操作类型，未派发，请核对任务与执行器版本", code="UNSUPPORTED_COMMAND"):
    from ..store import encoded
    from ..workspace_execution import sync_actions

    result = encoded({"state": "blocked", "error_code": code, "error": error,
                      "submitted": False, "dispatch_state": "not_started"})
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (result, row["id"]))
    if row["kind"] == "site_publish":
        from ..site_publication_receipts import accept
        accept(store,db,row,json.loads(result))
    if row["action_id"]:
        db.execute("UPDATE actions SET state='blocked',result=? WHERE id=? AND state='queued'",
                   (result, row["action_id"]))
        sync_actions(store, db)


def _handover_interlock(store, db, row, payload, intent):
    from ..web_control import interruption
    from ..portable_effects import check

    if row["kind"] == "verify":
        from ..review_queue import retire_stale
        return not retire_stale(store, db, row)
    try:
        if intent.may_submit and store.workspace and payload.get("target"):
            check(db, payload)
    except ValueError as exc:
        reason, code = str(exc), "TRANSFER_PENDING"
    else:
        stopped = interruption(store, db, payload, writing=intent.may_submit)
        if not stopped:
            return True
        reason, code = stopped
    _refuse(store, db, row, error=reason, code=code)
    if row["kind"] == "message_review":
        from ..message_review import accept_receipt
        accept_receipt(store, db, row, {"state": "blocked", "submitted": False, "error": reason})
    return False


def _site_scope(store,db,row,payload,intent):
    from ..execution_pause import ExecutionPaused
    if "reply_recovery" in payload:
        from .. import site_delivery
        try:
            site_delivery.verify_command(store, db, row["id"], payload)
        except (ExecutionPaused, KeyError, ValueError):
            # Do not give a stale worker the text of the original approval.
            _refuse(store, db, row, error=site_delivery.CHECK_EXPIRED, code="SITE_CHECK_EXPIRED")
            site_delivery.accept(store, db, row, payload, {"error_code": "SITE_CHECK_EXPIRED"})
            return False
    if intent.name == "site.editor.inspect":
        from ..site_inspection import verify as verify_editor
        try:
            verify_editor(store,db,payload)
        except (ValueError,OSError,ExecutionPaused) as exc:
            _refuse(store,db,row,error=str(exc),code="EDITOR_CHANGED")
            return False
    if row["kind"] == "site_publish":
        from ..site_publications import verify as verify_site
        try:
            verify_site(store,db,row,payload)
        except (ValueError,OSError,ExecutionPaused) as exc:
            _refuse(store,db,row,error=str(exc),code="SITE_PUBLICATION_CHANGED")
            return False
    if "scheduled_read" in payload:
        from ..scheduled_inboxes import verify
        try:
            verify(store, db, payload)
        except ValueError as exc:
            _refuse(store, db, row, error=str(exc), code="INBOX_CHANGED")
            return False
    return True


def _admit(store, db, row, payload, intent, version, cfg):
    from ..assistant_settings import compatible
    from .layout_holds import DRIFT, warning
    from ..batch_cancellation import cancel_commands, payload_cancelled
    from ..debug_authorization import may_dispatch
    from ..publication_dispatch import admit

    if intent is None or bool(row["action_id"]) != (row["kind"] in ("publish", "interact")):
        _refuse(store, db, row)
        return False
    if payload_cancelled(db, row):
        cancel_commands(db, payload["manual_run_id"])
        return False
    if not intent.account_probe and not _handover_interlock(store, db, row, payload, intent):
        return False
    if not _site_scope(store,db,row,payload,intent):
        return False
    if row["kind"] == "message_review":
        from ..message_review import current_request
        if not current_request(store, db, row["id"], payload):
            _refuse(store, db, row, error="原通知审批已变化，请先核对原通知", code="REVIEW_CHANGED")
            return False
    if intent.bound_read:
        from .endpoints import validate_read
        try:
            validate_read(store, db, row["id"], payload, cfg, version)
        except ValueError as exc:
            _refuse(store, db, row, error=str(exc), code="COLLECTION_CHANGED")
            return False
    if row["action_id"]:
        action = db.execute("SELECT * FROM actions WHERE id=?", (row["action_id"],)).fetchone()
        if not action or not compatible(db, action["version"], version) or action["state"] != "queued":
            db.execute("UPDATE commands SET state='cancelled' WHERE id=?", (row["id"],))
            return False
        if action["kind"] != payload.get("kind"):
            _refuse(store, db, row)
            return False
        if reason := warning(db, action["kind"]):
            _refuse(store, db, row, error=reason, code=DRIFT[action["kind"]])
            return False
        if not may_dispatch(store, db, row, action, version, cfg):
            return False
    return admit(store, db, row)


def _attach_attempt(store, db, worker, command, intent, endpoint):
    if intent.may_submit and store.workspace:
        writes.issue(store, db, worker, command, endpoint)
    elif intent.bound_read:
        from .endpoints import issue
        attempt = issue(store, db, worker, command["id"], endpoint)
        if attempt:
            command["read_attempt"] = attempt
    return command


def _web_compatible(cfg, protocol, payload):
    requires = "scheduled_read" in payload or cfg.get("publish_method") == "hybrid" or payload.get("readonly_inventory") == "site_notifications"
    return not requires or (type(protocol) is int and protocol == 1)


def _record_web_task(store, db, command, cfg):
    from ..web_activity import start
    start(db, command, cfg.get("publish_method", "normal"), store=store)
    if cfg.get("publish_method") == "hybrid":
        command["web_method"] = "hybrid"


def claim(store, worker, busy, *, takeover, wake_only, read_endpoint, turn=None, web_protocol=None):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        return claim_in_transaction(store, db, worker, busy, takeover=takeover, wake_only=wake_only,
                                    read_endpoint=read_endpoint, turn=turn, web_protocol=web_protocol)


def claim_in_transaction(store, db, worker, busy, *, takeover, wake_only, read_endpoint, turn=None, web_protocol=None):
    from ..browser_timing import EXECUTION_SECONDS
    from ..business_run import active
    from ..execution_pause import dispatch_block
    from ..store import encoded
    from ..web_control import block_reason, heartbeat, task_conflict
    from ..worker_heartbeat import heartbeat as record_heartbeat
    from ..worker_rotation import advance, cursor
    from ..workspace_execution import claim_account, sync_actions

    record_heartbeat(db, worker, wake_only)
    if not active(store, db):
        return None
    heartbeat(store, db, worker, takeover)
    store._expire(db)
    if store.workspace:
        from .endpoints import retire_disconnected, retire_offline_check
        retire_disconnected(store, db)
        if read_endpoint and read_endpoint.get("ready"):
            retire_offline_check(store, db, worker, read_endpoint)
    if busy or block_reason(db, login_check=True):
        return None
    if turn is not None and cursor(db, store.scope["account"], prefix="directory.")[1] != turn:
        return None
    if db.execute("SELECT 1 FROM commands WHERE state='running'").fetchone():
        return None
    policy = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    cfg = json.loads(policy["data"])
    only_read = dispatch_block(store, db) is not None
    row = _next(db, login_only=bool(task_conflict(db)), only_read=only_read, negotiated=read_endpoint is not None,
                site_editor=bool(read_endpoint and read_endpoint.get("site_editor_protocol") == 1),
                site_publish=bool(read_endpoint and read_endpoint.get("site_publish_protocol") == 1),
                site_reply=bool(read_endpoint and read_endpoint.get("site_reply_protocol") == 1),
                probe_only=wake_only or cfg["paused"] or not cfg["enabled"])
    if not row:
        return None
    payload = json.loads(row["payload"])
    if not _web_compatible(cfg, web_protocol, payload):
        return None
    intent = intent_of(row["kind"], payload)
    if only_read and intent and intent.bound_read:
        _refuse(store, db, row, error="网页操作已暂停，停止采集", code="COLLECTION_PAUSED")
        return None
    if not _admit(store, db, row, payload, intent, policy["version"], cfg):
        return None
    if not writes.available(store, db, worker, read_endpoint, intent, payload):
        return None

    expires = time.time() + (180 if payload.get("wake_probe") else EXECUTION_SECONDS)
    if not claim_account(store, db, {**dict(row), "expires": expires}, worker):
        return None
    if row["action_id"]:
        db.execute("UPDATE actions SET state='executing' WHERE id=?", (row["action_id"],))
        sync_actions(store, db)
    if store.workspace:
        payload["run_epoch"] = store.scope["run_epoch"]
    db.execute("UPDATE commands SET state='running',worker=?,expires=?,payload=? WHERE id=?",
               (worker, expires, encoded(payload), row["id"]))
    if row["kind"] == "verify":
        from ..review_queue import mark_running
        mark_running(db, row)
    command = {"id": row["id"], "kind": row["kind"], "intent": intent.name, "payload": payload, "expires": expires}
    _record_web_task(store, db, command, cfg)
    advance(store, db, turn)
    return _attach_attempt(store, db, worker, command, intent, read_endpoint)

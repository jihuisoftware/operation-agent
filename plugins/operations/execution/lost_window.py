"""Operator-initiated stop of a disconnected, provably unarmed preparation."""
import json
import time

from ..business_run import active
from ..manual_platforms import selected_topic
from ..phone_review import stamp
from ..publication_attempts import started, submission_evidence
from ..worker_heartbeat import HEARTBEAT_SECONDS, connected
from .intents import intent_of

STALE = "窗口、任务或提交许可已变化，请刷新原记录并核对，勿重复提交"
STOPPED = "STOPPED_BEFORE_PERMIT"


def _attempt(store, db, command):
    # Both the account slot and the actual platform principal must still
    # belong to this exact attempt. An expired or replaced lease proves nothing.
    scope = store.scope
    return db.execute(
        """SELECT w.*,e.seen FROM write_attempts w
           JOIN directory.read_endpoints e ON e.id=w.endpoint_id AND e.generation=w.generation
             AND e.epoch=w.epoch AND e.account=w.account AND e.business=? AND e.worker=?
           JOIN directory.write_clients wc ON wc.endpoint=e.id
           JOIN directory.account_leases l ON l.command_id=w.command_id AND l.worker=e.worker
             AND l.topic_id=? AND l.account_id=w.account AND l.expires=?
           JOIN directory.principal_leases p ON p.fence=w.fence AND p.command_id=w.command_id
             AND p.platform=w.platform AND p.principal=w.principal AND p.account=w.account
             AND p.topic=l.topic_id AND p.worker=l.worker AND p.expires=l.expires
           WHERE w.command_id=? AND w.epoch=? AND w.account=? AND e.ready=1
             AND NOT EXISTS (SELECT 1 FROM directory.invalid_write_leases WHERE fence=p.fence)
             AND NOT EXISTS (SELECT 1 FROM write_permits WHERE attempt=w.id)
             AND NOT EXISTS (SELECT 1 FROM write_receipts WHERE attempt=w.id)
             AND NOT EXISTS (SELECT 1 FROM legacy_write_claims WHERE command_id=w.command_id)
             AND NOT EXISTS (SELECT 1 FROM operator.submissions WHERE command=w.command_id)""",
        (scope["business_id"], command["worker"], scope["id"], command["expires"], command["id"],
         scope["run_epoch"], scope["account"]),
    ).fetchone()


def _unarmed(store, db, command, intents, *subject):
    from ..web_control import block_reason

    if not active(store, db) or not selected_topic(store, db) or block_reason(db):
        return None
    attempt = _attempt(store, db, command)
    if not attempt or attempt["seen"] > time.time() - HEARTBEAT_SECONDS:
        return None
    payload = json.loads(command["payload"])
    intent = intent_of(command["kind"], payload)
    if (not intent or intent.name not in intents
            or payload.get("account_id") != attempt["principal"]
            or payload.get("platform", "xiaohongshu") != attempt["platform"]
            or payload.get("run_epoch") != attempt["epoch"]):
        return None
    if started(db, command) or submission_evidence(json.loads(command["result"])):
        return None
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    return stamp(store, db, "stop-preparation", version, *subject,
                 command["id"], command["payload"], command["expires"], attempt["id"], attempt["fence"], attempt["seen"])


def _review(store, db, action, command):
    if (submission_evidence(json.loads(action["result"]))
            or db.execute("SELECT 1 FROM commands WHERE action_id=? AND id!=?",
                          (action["id"], command["id"])).fetchone()):
        return None
    return _unarmed(store, db, command, ("publish.post", "comment.create"),
                    action["id"], action["kind"], action["data"])


def _pending(store, db, action):
    if (not store.workspace or not action or action["state"] != "executing"
            or action["kind"] not in ("publish", "comment")):
        return None
    kind = "publish" if action["kind"] == "publish" else "interact"
    command = db.execute(
        """SELECT c.*,w.fence FROM commands c LEFT JOIN write_attempts w ON w.command_id=c.id
           WHERE c.action_id=? AND c.kind=? AND c.state='running' AND c.expires>?""",
        (action["id"], kind, time.time()),
    ).fetchone()
    if not command or not command["worker"] or connected(db, command["worker"]):
        return None
    return command


def offer(store, db, action):
    command = _pending(store, db, action)
    if command:
        return {"fence": command["fence"], "review": _review(store, db, action, command)}
    return None


def stopped_current(db, action, attempts):
    # A retry that expires in the queue has no attempt of its own. The last
    # history item can therefore belong to an earlier command.
    if action["state"] != "blocked" or not attempts or not attempts[0].get("operator_stopped"):
        return False
    latest = db.execute("""SELECT w.fence FROM commands c LEFT JOIN write_attempts w ON w.command_id=c.id
                           WHERE c.action_id=? ORDER BY c.rowid DESC LIMIT 1""", (action["id"],)).fetchone()
    return bool(latest and latest["fence"] == attempts[0]["fence"])


def _end(store, db, command, subject):
    from ..store import encoded
    from ..workspace_execution import release_account

    result = encoded({"state": "blocked", "submitted": False, "dispatch_state": "read_only",
                      "error_code": STOPPED, "error": "操作员已在提交许可发放前结束本次准备"})
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (result, command["id"]))
    release_account(store, db, command["id"], command["worker"])
    store.write_event(db, "preparation_stopped", {**subject, "command_id": command["id"],
                                                  "fence": command["fence"], "actor": "operator"})
    return result


def stop(store, identity, body):
    from ..workspace_execution import sync_actions

    # Serializes with permit_submit, late receipts and heartbeat renewal.
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        action = db.execute("SELECT * FROM actions WHERE id=?", (identity,)).fetchone()
        command = _pending(store, db, action)
        review = _review(store, db, action, command) if command else None
        if not review or body != {"review": review}:
            raise ValueError(STALE)
        result = _end(store, db, command, {"action_id": identity})
        db.execute("UPDATE actions SET state='blocked',result=? WHERE id=?", (result, identity))
        sync_actions(store, db)
    return True


def _notification(store, db, row):
    from ..message_review import SOURCES

    if (not store.workspace or row["status"] != "review_queued" or row["kind"] not in SOURCES
            or row["action_id"] or row["topic"] != store.scope["id"] or row["slot"] != store.scope["account"]):
        return None
    history = json.loads(row["history"])
    if not history or history[-1].get("event") not in ("execution_requested", "retry_requested"):
        return None
    command = db.execute(
        """SELECT c.*,w.fence FROM commands c LEFT JOIN write_attempts w ON w.command_id=c.id
           WHERE c.id=? AND c.kind='message_review' AND c.action_id IS NULL AND c.state='running'
             AND c.expires>? AND json_type(c.payload,'$.verify_only')='false'
             AND json_extract(c.payload,'$.message_id')=?""",
        (history[-1].get("command"), time.time(), row["id"]),
    ).fetchone()
    if not command or not command["worker"] or connected(db, command["worker"]):
        return None
    return command


def _notification_review(store, db, row, command):
    from ..message_review import review_record

    history = json.loads(row["history"])
    # Reapproving a partially completed plan would discard prior step evidence.
    if (row["phone_recheck"] or history[-1]["event"] != "execution_requested" or len(history) < 2
            or history[-2].get("event") != "approved"
            or any(event.get("event") in ("execution_requested", "retry_requested", "verify_requested",
                                         "checked", "phone_assigned") for event in history[:-1])):
        return None
    if json.loads(command["result"]) != {} or db.execute(
        """SELECT 1 FROM commands WHERE kind='message_review' AND id!=?
           AND json_extract(payload,'$.message_id')=? LIMIT 1""", (command["id"], row["id"])
    ).fetchone():
        return None
    payload = json.loads(command["payload"])
    plan = review_record(row)
    if (payload.get("previously_verified") != {} or "phone_check" in payload or payload.get("account_id") != row["account"]
            or payload.get("target") != row["target"] or payload.get("source") != row["kind"].split(":")[-1]
            or payload.get("proposal") != {key: plan.get(key) for key in ("actions", "reply", "reason")}):
        return None
    return _unarmed(store, db, command, ("message.apply",), row["id"], row["kind"], row["revision"], row["item"])


def notification_offer(store, db, row):
    command = _notification(store, db, row)
    if command:
        return {"fence": command["fence"], "review": _notification_review(store, db, row, command)}
    return None


def stop_notification(store, identity, body):
    from .. import message_review, messages

    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = message_review.expected(store, db, identity, body.get("revision"), ("review_queued",))
        command = _notification(store, db, row)
        review = _notification_review(store, db, row, command) if command else None
        if not review or body.keys() != {"operation", "revision", "review"} or body["review"] != review:
            raise messages.Conflict(STALE)
        _end(store, db, command, {"message_id": identity})
        message_review.update(store, db, row, "review_pending",
                              {"event": "preparation_stopped", "command": command["id"], "actor": "operator"},
                              "已在提交前结束准备，请重新审核整份方案")
    return {"ok": True}

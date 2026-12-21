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


def _review(store, db, action, command):
    from ..web_control import block_reason

    if not active(store, db) or not selected_topic(store, db) or block_reason(db):
        return None
    attempt = _attempt(store, db, command)
    if not attempt or attempt["seen"] > time.time() - HEARTBEAT_SECONDS:
        return None
    payload = json.loads(command["payload"])
    intent = intent_of(command["kind"], payload)
    if (not intent or intent.name not in ("publish.post", "comment.create")
            or payload.get("account_id") != attempt["principal"]
            or payload.get("platform", "xiaohongshu") != attempt["platform"]
            or payload.get("run_epoch") != attempt["epoch"]):
        return None
    if (started(db, command) or submission_evidence(json.loads(action["result"]))
            or submission_evidence(json.loads(command["result"]))
            or db.execute("SELECT 1 FROM commands WHERE action_id=? AND id!=?",
                          (action["id"], command["id"])).fetchone()):
        return None
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    return stamp(store, db, "stop-preparation", version, action["id"], action["kind"], action["data"],
                 command["id"], command["payload"], command["expires"], attempt["id"], attempt["fence"], attempt["seen"])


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


def stop(store, identity, body):
    from ..store import encoded
    from ..workspace_execution import release_account, sync_actions

    # Serializes with permit_submit, late receipts and heartbeat renewal.
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        action = db.execute("SELECT * FROM actions WHERE id=?", (identity,)).fetchone()
        command = _pending(store, db, action)
        review = _review(store, db, action, command) if command else None
        if not review or body != {"review": review}:
            raise ValueError(STALE)
        result = encoded({"state": "blocked", "submitted": False, "dispatch_state": "read_only",
                          "error_code": STOPPED, "error": "操作员已在提交许可发放前结束本次准备"})
        db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (result, command["id"]))
        db.execute("UPDATE actions SET state='blocked',result=? WHERE id=?", (result, identity))
        release_account(store, db, command["id"], command["worker"])
        sync_actions(store, db)
        store.write_event(db, "preparation_stopped", {"action_id": identity, "command_id": command["id"],
                                                       "fence": command["fence"], "actor": "operator"})
    return True

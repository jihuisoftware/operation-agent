"""Durable, profile-local desktop notifications. Claim, then acknowledge after delivery."""

import time
from .business_run import current
from .execution import carryover_notices
from .policy import now_iso

SCHEMA = carryover_notices.SCHEMA + """
CREATE TABLE IF NOT EXISTS operator_notices(
 id TEXT PRIMARY KEY, business TEXT NOT NULL, epoch INTEGER NOT NULL, topic TEXT NOT NULL,
 message TEXT NOT NULL, report_id TEXT, created TEXT NOT NULL, worker TEXT, expires REAL NOT NULL DEFAULT 0, delivered TEXT);
CREATE INDEX IF NOT EXISTS pending_operator_notices ON operator_notices(business,epoch,delivered,created);
"""


def enqueue(store, db, kind, record, message, *, report_id=None):
    if not store.workspace or getattr(store, "debug_id", None):
        return
    from .operator_memory import identity

    scope = store.scope
    key = identity(scope["business_id"], scope["run_epoch"], kind, record)
    if kind == "distribution":
        key = "distribution:" + key
    db.execute(
        "INSERT OR IGNORE INTO directory.operator_notices(id,business,epoch,topic,message,report_id,created) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            key,
            scope["business_id"],
            scope["run_epoch"],
            scope["id"],
            message[:240],
            report_id,
            now_iso(),
        ),
    )


def withdraw_review(store, db, task_id, revision):
    """Do not redeliver a superseded review or erase previously acknowledged history."""
    from .operator_memory import identity

    scope = store.scope
    key = identity(scope["business_id"], scope["run_epoch"], "review", [task_id, revision])
    db.execute(
        "DELETE FROM directory.operator_notices WHERE id=? AND business=? AND epoch=? AND topic=? AND delivered IS NULL",
        (key, scope["business_id"], scope["run_epoch"], scope["id"]),
    )


def claim(directory, db, account, worker, acknowledged):
    business, epoch = current(directory, db)
    if (
        not business
        or not db.execute(
            "SELECT 1 FROM businesses WHERE id=? AND account=? AND paused=0 AND archived=0",
            (business, account),
        ).fetchone()
    ):
        return []
    if isinstance(acknowledged, list) and acknowledged:
        receipts = [(now_iso(), key, business, epoch, worker)
                    for key in acknowledged[:20] if isinstance(key, str)]
        db.executemany(
            "UPDATE operator_notices SET delivered=? WHERE id=? AND business=? AND epoch=? "
            "AND worker=? AND delivered IS NULL",
            receipts,
        )
        carryover_notices.acknowledge(db, receipts)
    now = time.time()
    if acknowledged:
        db.execute(
            "DELETE FROM operator_notices WHERE epoch<? OR (delivered IS NOT NULL AND julianday(delivered)<julianday('now','-30 days'))",
            (epoch,),
        )
    rows = db.execute(
        """SELECT n.id,n.topic,n.message,n.report_id,n.created FROM operator_notices n
              JOIN topics t ON n.topic=t.id AND n.business=t.business_id
              WHERE n.business=? AND n.epoch=? AND n.delivered IS NULL AND n.expires<=? AND t.archived=0
              ORDER BY n.created LIMIT 5""",
        (business, epoch, now),
    ).fetchall()
    db.executemany(
        "UPDATE operator_notices SET worker=?,expires=? WHERE id=?",
        [(worker, now + 45, r["id"]) for r in rows],
    )
    return [
        {
            "id": r["id"],
            "scope": {"topic_id": r["topic"], "business_id": business},
            "message": r["message"],
            "report_id": r["report_id"],
            "created": r["created"],
            **({"destination": "distribution"} if r["id"].startswith("distribution:") else {}),
        }
        for r in rows
    ]

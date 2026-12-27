"""Lease one read-only reminder per topic day while its normal heartbeat is refreshed."""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
import logging
import time

from ..policy import stored_policy

# Only the delivery state is durable. A disconnected window cannot leave a
# stale count or an old message to be delivered by a downgraded client.
SCHEMA = """
CREATE TABLE IF NOT EXISTS carryover_notices(
    topic TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    day TEXT NOT NULL, business TEXT NOT NULL, epoch INTEGER NOT NULL,
    id TEXT NOT NULL UNIQUE, worker TEXT NOT NULL, expires REAL NOT NULL,
    delivered TEXT, PRIMARY KEY(topic,day));
CREATE TRIGGER IF NOT EXISTS purge_carryover_notices AFTER UPDATE OF archived ON topics
WHEN NEW.archived=3 BEGIN
    DELETE FROM carryover_notices WHERE topic=NEW.id;
END;
"""


@contextmanager
def _delivery(db):
    from ..dispatch_status import TOPIC_ERRORS

    # Preserve heartbeat updates and regular notices on a recoverable delivery
    # failure. SQLite may already have rolled back a whole transaction on I/O errors.
    db.execute("SAVEPOINT check_reminder")
    try:
        yield
    except TOPIC_ERRORS:
        if not db.in_transaction:
            raise
        db.execute("ROLLBACK TO check_reminder")
        logging.getLogger(__name__).exception("跨日核对提醒暂不可用")
    finally:
        if db.in_transaction:
            db.execute("RELEASE check_reminder")


def acknowledge(db, receipts):
    with _delivery(db):
        db.executemany(
            """UPDATE carryover_notices SET delivered=?
            WHERE id=? AND business=? AND epoch=? AND worker=? AND delivered IS NULL""",
            receipts,
        )


def _due(store, db, include_inbox, include_drafts):
    from . import carryover_drafts
    from .carryover_inbox import available

    if db.execute("SELECT 1 FROM actions WHERE state IN ('submitted','unknown') LIMIT 1").fetchone():
        return True
    return (include_inbox and available(store, db)) or (include_drafts and carryover_drafts.available(store, db, include_drafts))


def _claim(store, db, worker, include_inbox, include_drafts):
    from ..business_run import active
    from ..daily_tasks import period
    from ..operator_memory import identity
    from ..web_control import account_state, scope_account
    from .carryover import summary

    if not _due(store, db, include_inbox, include_drafts):
        return None
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    now = time.time()
    moment = datetime.fromtimestamp(now, UTC)
    local, opened = period(policy, moment)
    day = local.date().isoformat()
    if (
        not opened
        or policy["paused"]
        or not policy["enabled"]
        or (policy["deadline"] and policy["deadline"][:10] < day)
    ):
        return None
    scope = store.scope
    topic, business, epoch = scope["id"], scope["business_id"], scope["run_epoch"]
    if db.execute(
        """SELECT 1 FROM directory.carryover_notices
        WHERE topic=? AND day=? AND (delivered IS NOT NULL OR (epoch=? AND expires>?))""",
        (topic, day, epoch, now),
    ).fetchone():
        return None
    if not active(store, db) or scope_account(store, db) != scope["account"]:
        return None
    if account_state(db, scope["account"], cleanup=False)["held"]:
        return None
    backlog = summary(store, db, policy, day, include_inbox=include_inbox, include_drafts=include_drafts)
    inbox = backlog.get("inbox", {})
    drafts = backlog.get("drafts", {})
    total = backlog["count"] + inbox.get("total", 0) + drafts.get("total", 0)
    if not total:
        return None
    oldest = min(filter(None, (backlog["oldest_day"], inbox.get("oldest_day"), drafts.get("oldest_day"))))
    key = identity("carryover", business, topic, day, epoch)
    db.execute(
        """INSERT INTO directory.carryover_notices(topic,day,business,epoch,id,worker,expires)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(topic,day) DO UPDATE SET
        epoch=excluded.epoch,id=excluded.id,worker=excluded.worker,expires=excluded.expires""",
        (topic, day, business, epoch, key, worker, now + 45),
    )
    db.execute(
        "DELETE FROM directory.carryover_notices WHERE topic=? AND day<date(?,'-30 days')", (topic, day)
    )
    return {
        "id": key,
        "scope": dict(topic_id=topic, business_id=business),
        "carryover_day": day,
        "created": moment.isoformat(),
        "message": f"{scope['name']} · 跨日待核对 {total} 条，最早 {oldest}。请核对原记录，不重发。",
    }


def collect(store, db, worker, reminders, *, include_inbox, include_drafts=False):
    if reminders is None or len(reminders) >= 5:
        return
    with _delivery(db):
        item = _claim(store, db, worker, include_inbox, include_drafts)
        if item:
            reminders.append(item)

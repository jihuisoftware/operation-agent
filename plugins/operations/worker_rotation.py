"""Per-account poll planning. Only a committed command spends a topic's turn."""
import json
import time

from .worker_heartbeat import HEARTBEAT_SECONDS

SCHEMA = """
CREATE TABLE IF NOT EXISTS broker_turns(
 account TEXT PRIMARY KEY, topic TEXT NOT NULL, serial INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS broker_workers(
 account TEXT NOT NULL, worker TEXT NOT NULL, business TEXT NOT NULL, epoch INTEGER NOT NULL,
 wake INTEGER NOT NULL, seen REAL NOT NULL, PRIMARY KEY(account,worker));
CREATE INDEX IF NOT EXISTS broker_workers_seen ON broker_workers(seen);
CREATE TABLE IF NOT EXISTS broker_topics(
 topic TEXT PRIMARY KEY REFERENCES topics(id) ON DELETE CASCADE,
 account TEXT NOT NULL, epoch INTEGER NOT NULL, checked REAL NOT NULL,
 queued INTEGER NOT NULL, report TEXT, notices TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS broker_by_account ON broker_topics(account,epoch);
"""
REFRESH_SECONDS = HEARTBEAT_SECONDS / 3

TOPIC_SCHEMA = """
CREATE INDEX IF NOT EXISTS commands_waiting ON commands(state) WHERE state='queued';
CREATE INDEX IF NOT EXISTS publication_notice_recent ON events(id DESC) WHERE kind='publication_notice';
"""


def install(db):
    """Only workspace connections have the directory attached. Old writers need no UDF."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ownership'").fetchone():
        return
    # A TEMP trigger can update an attached DB. SQLite requires an unqualified
    # target inside its body. Any rollback restores the hint together with the job.
    db.execute("""CREATE TEMP TRIGGER broker_enqueue AFTER INSERT ON main.commands
               WHEN NEW.state='queued' BEGIN
               UPDATE broker_topics SET queued=1 WHERE topic=(SELECT topic_id FROM main.ownership); END""")
    for name, statement, condition in _INVALIDATIONS:
        db.execute(f"""CREATE TEMP TRIGGER broker_{name} AFTER {statement} WHEN {condition}
                     BEGIN DELETE FROM broker_topics WHERE topic=(SELECT topic_id FROM main.ownership); END""")


_INVALIDATIONS = (
    ("command", "INSERT ON main.commands", "NEW.state='running'"),
    ("start", "UPDATE OF state ON main.commands", "NEW.state IN ('queued','running')"),
    ("notice", "INSERT ON main.events", "NEW.kind='publication_notice'"),
    ("withdraw", "DELETE ON main.events", "OLD.kind='publication_notice'"),
    ("report", "INSERT ON main.objects", "NEW.kind IN ('report','kanban_publication','content_release')"),
    ("edit", "UPDATE OF data,kind ON main.objects",
     "NEW.kind IN ('report','kanban_publication','content_release') OR OLD.kind='report'"),
    ("remove", "DELETE ON main.objects", "OLD.kind='report'"),
)


def cursor(db, account, *, prefix=""):
    row = db.execute(f"SELECT topic,serial FROM {prefix}broker_turns WHERE account=?", (account,)).fetchone()
    return tuple(row) if row else (None, 0)


def advance(store, db, turn):
    if turn is None:
        return
    db.execute("""INSERT INTO directory.broker_turns VALUES (?,?,?)
                ON CONFLICT(account) DO UPDATE SET topic=excluded.topic,serial=excluded.serial""",
               (store.scope["account"], store.scope["id"], turn + 1))


def ordered(topics, previous):
    for i, topic in enumerate(topics):
        if topic["id"] == previous:
            return topics[i + 1:] + topics[:i + 1]
    return topics


def occupied(directory, account, turn):
    """Another poll may have won this turn between planning and opening its first topic."""
    with directory.connection() as db:
        return cursor(db, account)[1] != turn or db.execute(
            "SELECT 1 FROM account_leases WHERE account_id=? AND expires>?", (account, time.time())).fetchone() is not None


def plan(db, account, worker, business, epoch, wake):
    """A fresh hint may suppress work, never authorize it. Recover older writes on a bounded sweep."""
    now = time.time()
    db.execute("DELETE FROM broker_workers WHERE seen<=? OR seen>?", (now - HEARTBEAT_SECONDS, now))
    last = db.execute("SELECT wake FROM broker_workers WHERE account=? AND worker=?", (account, worker)).fetchone()
    db.execute("INSERT OR REPLACE INTO broker_workers VALUES (?,?,?,?,?,?)",
               (account, worker, business, epoch, int(wake), now))
    if wake and (not last or not last["wake"]):
        # Retire any ordinary per-topic heartbeat written by the same window.
        return {}
    hints = {}
    for row in db.execute("SELECT * FROM broker_topics WHERE account=? AND epoch=?", (account, epoch)):
        if now - REFRESH_SECONDS < row["checked"] <= now:
            hints[row["topic"]] = row
    # This transaction elects one window to refresh expired entries. New queues
    # set the candidate bit, so they never wait for the refresh clock.
    db.execute("""UPDATE broker_topics SET checked=? WHERE account=? AND epoch=?
                AND (checked<=? OR checked>?)""", (now, account, epoch, now - REFRESH_SECONDS, now))
    return hints


def invalidate(db, account, epoch, issues):
    # plan() advanced the shared sweep clock before checking each topic. A
    # failed refresh must not leave yesterday's projection looking fresh.
    db.executemany("DELETE FROM broker_topics WHERE topic=? AND account=? AND epoch=?",
                   [(issue["topic_id"], account, epoch) for issue in issues])


def remember(store, db, report, notices):
    # Project the owning action while the topic is already open. Never reopen
    # all sibling topics on an idle poll just to resolve a busy account.
    running = db.execute("""SELECT c.id,c.worker,a.id AS action_id,a.kind,
                              CASE WHEN c.kind='message_review' AND c.action_id IS NULL
                                AND json_type(c.payload,'$.verify_only')='false'
                                AND json_extract(c.payload,'$.run_epoch')=?
                                AND json_extract(c.payload,'$.source') IN ('reply','follow')
                                THEN json_extract(c.payload,'$.message_id') END AS message_id
                            FROM commands c LEFT JOIN actions a ON a.id=c.action_id
                              AND a.state='executing' AND json_extract(c.payload,'$.run_epoch')=?
                              AND ((c.kind='publish' AND a.kind='publish') OR
                                   (c.kind='interact' AND a.kind='comment'))
                            WHERE c.state='running' LIMIT 1""", (store.scope["run_epoch"],) * 2).fetchone()
    if running:
        db.execute("DELETE FROM directory.broker_topics WHERE topic=?", (store.scope["id"],))
        return True, running if running["action_id"] or running["message_id"] else None
    queued = db.execute("SELECT 1 FROM commands WHERE state='queued' LIMIT 1").fetchone()
    db.execute("INSERT OR REPLACE INTO directory.broker_topics VALUES (?,?,?,?,?,?,?)",
               (store.scope["id"], store.scope["account"], store.scope["run_epoch"], time.time(),
                int(bool(queued)), json.dumps(report) if report else None, json.dumps(notices)))
    return bool(queued), None


def projection(hint):
    return (json.loads(hint["report"]) if hint["report"] else None, json.loads(hint["notices"]))

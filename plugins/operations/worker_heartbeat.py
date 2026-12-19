"""A recovering window can report login state without admitting scheduled work."""
import time

HEARTBEAT_SECONDS = 15


def heartbeat(db, worker, wake_only):
    now = time.time()
    if wake_only:
        db.execute("DELETE FROM workers WHERE id=?", (worker,))
        db.execute("INSERT OR REPLACE INTO wake_workers VALUES (?,?)", (worker, now))
    else:
        db.execute("DELETE FROM wake_workers WHERE id=?", (worker,))
        db.execute("INSERT OR REPLACE INTO workers VALUES (?,?)", (worker, now))


def account_seen(db, worker=None, *, include_wake=False):
    if not any(row[1] == 'directory' for row in db.execute('PRAGMA database_list')):
        return None
    return db.execute("""SELECT max(w.seen) FROM directory.broker_workers w
                      JOIN main.ownership o ON o.business_id=w.business
                      JOIN directory.businesses b ON b.id=w.business AND b.account=w.account
                      JOIN directory.topics t ON t.id=o.topic_id AND t.business_id=b.id
                      JOIN operator.owner r ON r.business=b.id AND r.epoch=w.epoch
                      WHERE b.archived=0 AND t.archived=0 AND b.paused=0 AND (? OR w.wake=0)
                        AND (? IS NULL OR w.worker=?)""", (include_wake, worker, worker)).fetchone()[0]


def connected(db, worker=None):
    cutoff = time.time() - HEARTBEAT_SECONDS
    query = "SELECT 1 FROM (SELECT id,seen FROM workers UNION ALL SELECT id,seen FROM wake_workers) WHERE seen>?"
    if worker is not None:
        query += " AND id=?"
    if db.execute(query, (cutoff, worker) if worker is not None else (cutoff,)).fetchone():
        return True
    return (account_seen(db, worker, include_wake=True) or 0) > cutoff

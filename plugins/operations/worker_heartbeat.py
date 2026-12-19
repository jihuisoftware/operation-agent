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


def connected(db, worker=None):
    cutoff = time.time() - HEARTBEAT_SECONDS
    query = "SELECT 1 FROM (SELECT id,seen FROM workers UNION ALL SELECT id,seen FROM wake_workers) WHERE seen>?"
    if worker is not None:
        return db.execute(query + " AND id=?", (cutoff, worker)).fetchone() is not None
    return db.execute(query, (cutoff,)).fetchone() is not None

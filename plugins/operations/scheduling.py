"""One Profile schedule, independent of any particular business or topic."""
import json
import time
from .policy import now_iso


def clock_sample():
    return time.time(), time.monotonic()


def slept_since(previous, current):
    # On macOS the monotonic clock stops in sleep. A late cron tick alone
    # (e.g. slow generation) must not look like a suspended machine.
    elapsed = current[0] - previous[0]
    awake = current[1] - previous[1]
    return awake >= 0 and elapsed - awake >= 10


def waiting_for_wake(db):
    """Keep a short maintenance wake from consuming a scheduled slot."""
    current = clock_sample()
    row = db.execute("SELECT data FROM preferences WHERE id='dispatch_clock'").fetchone()
    previous = json.loads(row[0]) if row else {}
    wait_until = previous.get("wait_until", 0)
    if previous and slept_since(previous["sample"], current):
        wait_until = current[1] + 20
    elif previous and current[1] < previous["sample"][1]:
        wait_until = 0
    db.execute(
        "INSERT OR REPLACE INTO preferences VALUES ('dispatch_clock',?)",
        (json.dumps({"sample": current, "wait_until": wait_until}),),
    )
    return current[1] < wait_until


def schedule_id(store, db=None):
    if db is None:
        with (store.workspace.connection() if store.workspace else store.connection()) as connection:
            return schedule_id(store, connection)
    query = "SELECT data FROM preferences WHERE id='schedule'" if store.workspace else "SELECT data FROM objects WHERE kind='schedule' ORDER BY created DESC LIMIT 1"
    row = db.execute(query).fetchone()
    return json.loads(row[0])['job_id'] if row else None


def save_schedule(store, db, identity):
    data = json.dumps({'job_id': identity})
    if store.workspace:
        db.execute("INSERT OR REPLACE INTO preferences VALUES ('schedule',?)", (data,))
    else:
        db.execute("INSERT OR REPLACE INTO objects VALUES ('schedule','schedule',?,?)", (data, now_iso()))

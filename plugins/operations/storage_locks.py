"""Bound SQLite lock waits only while handling a browser heartbeat."""

from contextlib import contextmanager
from contextvars import ContextVar
import sqlite3
from time import monotonic

# Windows poll every two seconds. Leave room for the other topics, the
# account lease and the final ownership check inside the presence window.
POLL_WAIT = 1.0
TOPIC_WAIT = 0.2
_wait: ContextVar[tuple[float, float | None] | None] = ContextVar("operations_lock_wait", default=None)


@contextmanager
def poll_wait(*, sweep_deadline=None):
    # The directory is resolved before the route runs. Do not store a shorter
    # timeout on a reusable directory or leak it to concurrent saves / receipts.
    limit = POLL_WAIT if sweep_deadline is None else TOPIC_WAIT
    token = _wait.set((limit, sweep_deadline))
    try:
        yield
    finally:
        _wait.reset(token)


def lock_wait(default=5.0):
    scoped = _wait.get()
    if scoped is None:
        return default
    limit, deadline = scoped
    if deadline is not None:
        # After the shared wait is spent, still visit every available topic.
        limit = min(limit, max(0.0, deadline - monotonic()))
    return min(default, limit)


def busy(error):
    if not isinstance(error, sqlite3.OperationalError):
        return False
    code = getattr(error, "sqlite_errorcode", 0) & 0xff
    return code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED} or str(error).lower() in {
        "database is locked", "database table is locked",
    }

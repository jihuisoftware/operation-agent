"""Bound SQLite waits for heartbeats, topic admission and overview refreshes."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import sqlite3
from threading import Lock
from time import monotonic
from weakref import WeakValueDictionary

# Windows poll every two seconds. Leave room for the other topics, the
# account lease and the final ownership check inside the presence window.
POLL_WAIT = 1.0
TOPIC_WAIT = 0.2
_wait: ContextVar[tuple[float, float | None] | None] = ContextVar("operations_lock_wait", default=None)
_accounts = WeakValueDictionary()
_registry = Lock()


def account_polls(poll):
    """Keep local windows from racing each other for the same attached databases."""
    @wraps(poll)
    def ordered(directory, account, *args, **kwargs):
        if not isinstance(account, str):
            return poll(directory, account, *args, **kwargs)
        # Requests construct separate Workspaces objects for the same profile.
        with _registry:
            gate = _accounts.setdefault((directory.path, account), Lock())
        # Leave time for the heartbeat even if another request stalls. SQLite
        # still arbitrates every claim, including polls in another process.
        acquired = gate.acquire(timeout=4 * POLL_WAIT)
        try:
            return poll(directory, account, *args, **kwargs)
        finally:
            if acquired:
                gate.release()

    return ordered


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


class TopicWait:
    """Share a short wait across one scan, excluding work done under an acquired lease."""

    def __init__(self):
        self.remaining = POLL_WAIT

    @contextmanager
    def opening(self):
        deadline = monotonic() + self.remaining
        try:
            with poll_wait(sweep_deadline=deadline):
                yield
        finally:
            self.remaining = max(0, deadline - monotonic())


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

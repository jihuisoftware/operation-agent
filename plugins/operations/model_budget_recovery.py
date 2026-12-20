"""Reconcile abandoned reservations without treating missing receipts as free usage."""
from contextlib import nullcontext
import json
import os
import time

import psutil

from .model_budget_ledger import prefix, topic_id
from .model_budget_receipts import EvidenceMismatch, MISMATCH, Receipt, apply, binding, read_runtime, watch

OWNER_SCHEMA = '''CREATE TABLE IF NOT EXISTS {prefix}model_budget_owners (
    id TEXT PRIMARY KEY, pid INTEGER NOT NULL, process_started REAL NOT NULL,
    context TEXT, after_row INTEGER NOT NULL DEFAULT 0);'''


def initialize(db, prefix):
    db.execute(OWNER_SCHEMA.format(prefix=prefix))


def own(db, prefix, identity):
    db.execute(f'INSERT INTO {prefix}model_budget_owners(id,pid,process_started) VALUES (?,?,?)',
               (identity, os.getpid(), psutil.Process().create_time()))
    watch(db, prefix, identity, time.time())


def _matches_task(identity, task):
    # The portrait generator adds the request ID to its owned image task.
    return task == identity or (identity.startswith("assistant-image:")
                                and task == identity + ":" + identity.rsplit(":", 1)[-1])


def attach(store, identity, context, after):
    name = prefix(store)
    fields = binding(store, context)
    if not fields or type(after) is not int or after < 0:
        raise ValueError(MISMATCH)
    if not _matches_task(identity, fields["task_id"]):
        raise ValueError(MISMATCH)
    with store.connection() as db:
        changed = db.execute(f"""UPDATE {name}model_budget_owners SET context=?,after_row=?
                             WHERE id=? AND context IS NULL AND EXISTS (
                             SELECT 1 FROM {name}model_budget_usage WHERE id=? AND topic_id=? AND state='pending')""",
                             (json.dumps(fields), after, identity, identity, topic_id(store)))
        if not changed.rowcount:
            raise ValueError(MISMATCH)


def alive(row):
    if row['pid'] is None:
        return False
    try:
        return abs(psutil.Process(row['pid']).create_time() - row['process_started']) < 0.01
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def _entries(store, now, identity, connection):
    name = prefix(store)
    source = f"""SELECT u.id,u.topic_id,u.state,u.tokens,o.pid,o.process_started,o.context,o.after_row,
                c.deadline,c.reason,c.attempts FROM {name}model_budget_usage u
                LEFT JOIN {name}model_budget_owners o ON o.id=u.id
                LEFT JOIN {name}model_budget_checks c ON c.id=u.id"""
    with store.connection() if connection is None else nullcontext(connection) as db:
        if identity is not None:
            row = db.execute(source + " WHERE u.id=? AND u.topic_id=? AND u.exempt=0",
                             (identity, topic_id(store))).fetchone()
            if not row:
                raise ValueError("未找到当前主题的模型用量记录")
            return [] if row["state"] == "confirmed" else [row]
        pending = db.execute(source + " WHERE u.state='pending'").fetchall()
        due = db.execute(source + f""" WHERE u.state='unknown' AND u.id IN (
                         SELECT id FROM {name}model_budget_checks WHERE revisit<=? ORDER BY revisit LIMIT 32)""",
                         (now,)).fetchall()
    return pending + due


def _reconcile(store, row, now):
    live = alive(row)
    if live and row["state"] == "pending":
        if row["deadline"] is None:
            # Pre-upgrade live calls have a PID but no timestamp. Give them one normal window.
            with store.connection() as db:
                watch(db, prefix(store), row["id"], now)
            return
        if row["deadline"] > now:
            return
    context = json.loads(row["context"] or "null")
    try:
        if context and (context.get("topic_id", "") != row["topic_id"]
                        or not _matches_task(row["id"], context.get("task_id"))):
            raise EvidenceMismatch(MISMATCH)
        observed = read_runtime(store, context, row["after_row"])
    except EvidenceMismatch:
        # In older ledgers several reservations could share a run. Their row ranges
        # have no reliable upper bound, so the same attempt must not be counted twice.
        apply(store, row["id"], row["topic_id"], Receipt(row["tokens"], False, row["attempts"] or 0),
              "unmatched", now=now)
        return
    # An expired live task can still make another provider attempt. Count the
    # lower bound now and let normal completion supply the final total.
    waiting = live and observed.running
    receipt = Receipt(observed.tokens, observed.complete and not waiting, observed.attempts)
    reason = row["reason"] if row["state"] == "unknown" else ("timeout" if live else "interrupted")
    apply(store, row["id"], row["topic_id"], receipt, "recovered" if receipt.complete else reason or "missing",
          now=now, revisit=now + 60 if waiting else None)


def recover(store, *, now=None, identity=None, connection=None):
    stamp = time.time() if now is None else now
    for row in _entries(store, stamp, identity, connection):
        _reconcile(store, row, stamp)

"""Settle one durable reservation from its own provider attempts. No prompts or prices inferred."""
from dataclasses import dataclass
import math
import re
import time

from .model_budget_ledger import prefix, topic_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS {prefix}model_budget_checks(
 id TEXT PRIMARY KEY, reserved REAL, deadline REAL, checked REAL, reason TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, amount REAL, currency TEXT, revisit REAL);
CREATE INDEX IF NOT EXISTS {prefix}model_budget_revisit ON model_budget_checks(revisit) WHERE revisit IS NOT NULL;
CREATE INDEX IF NOT EXISTS {prefix}model_budget_pending ON model_budget_usage(state) WHERE state='pending';
CREATE INDEX IF NOT EXISTS {prefix}model_budget_topic_day ON model_budget_usage(topic_id,day);
"""
MISMATCH = "模型用量回执与原主题或任务不一致"


class EvidenceMismatch(ValueError):
    """Keep a mismatched runtime record out of its purported owner's totals."""


@dataclass(frozen=True)
class Receipt:
    tokens: int
    complete: bool
    attempts: int = 0
    running: bool = False


def watch(db, name, identity, now):
    from .model import REQUEST_TIMEOUT

    db.execute(f"""INSERT OR IGNORE INTO {name}model_budget_checks(id,reserved,deadline,reason)
                   VALUES (?,?,?,'waiting')""", (identity, now, now + REQUEST_TIMEOUT))


def binding(store, context):
    if not context:
        return None
    scope = store.scope or {}
    task = context.get("task_id")
    if (not isinstance(task, str) or not task or context.get("topic_id", "") != topic_id(store)
            or context.get("business_id", "") != scope.get("business_id", "")):
        raise ValueError(MISMATCH)
    return {key: context.get(key, "") for key in ("task_id", "topic_id", "business_id")}


def read_runtime(store, context, after, *, auth_refused=False):
    if not context:
        return Receipt(0, False)
    from agent.token_ledger import connection
    # Never follow a path from serialized context.
    with connection(store.usage_db_path) as db:
        rows = db.execute("""SELECT c.state,c.total_tokens,c.error_type,t.state AS task_state,
                            t.business_id,t.topic_id FROM token_usage_calls c
                            JOIN token_usage_tasks t ON t.id=c.task_id
                            WHERE c.task_id=? AND c.rowid>?""", (context["task_id"], after)).fetchall()
    if not rows:
        return Receipt(0, False)
    if any(rows[0][key] != context.get(key, "") for key in ("business_id", "topic_id")):
        raise EvidenceMismatch(MISMATCH)
    complete = True
    tokens = 0
    for row in rows:
        value = row["total_tokens"]
        if row["state"] == "confirmed" and type(value) is int and value >= 0:
            tokens += value
        elif not (auth_refused and row["state"] == "failed" and row["error_type"] == "AuthenticationError"):
            complete = False
    return Receipt(tokens, complete, len(rows), rows[0]["task_state"] == "running")


def price(usage):
    if not isinstance(usage, dict):
        return None, None
    amount, currency = usage.get("cost"), usage.get("currency")
    if (type(amount) not in (float, int) or not 0 <= amount < 1e100 or not math.isfinite(amount)
            or not isinstance(currency, str) or not re.fullmatch("[a-zA-Z]{3}", currency)):
        return None, None
    return amount, currency.upper()


def apply(store, identity, topic, receipt, reason, *, now=None, cost=(None, None), revisit=None):
    """Use absolute totals, so overlapping recovery, live completion and replay cannot add twice."""
    name = prefix(store)
    stamp = time.time() if now is None else now
    state = "confirmed" if receipt.complete else "unknown"
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(f"""SELECT u.state,u.tokens,c.attempts FROM {name}model_budget_usage u
                            LEFT JOIN {name}model_budget_checks c ON c.id=u.id
                            WHERE u.id=? AND u.topic_id=?""", (identity, topic)).fetchone()
        if not row:
            raise ValueError(MISMATCH)
        if row["state"] == "confirmed":
            if receipt.complete and receipt.tokens == row["tokens"] and cost[0] is not None:
                db.execute(f"""UPDATE {name}model_budget_checks SET amount=?,currency=?
                               WHERE id=? AND amount IS NULL""", (*cost, identity))
            return
        if receipt.tokens < row["tokens"] or receipt.attempts < (row["attempts"] or 0):
            return
        db.execute(f"UPDATE {name}model_budget_usage SET state=?,tokens=? WHERE id=?",
                   (state, receipt.tokens, identity))
        db.execute(f"""INSERT INTO {name}model_budget_checks(id,checked,reason,attempts,amount,currency,revisit)
                    VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    checked=excluded.checked,reason=excluded.reason,attempts=excluded.attempts,
                    amount=coalesce(amount,excluded.amount),currency=coalesce(currency,excluded.currency),
                    revisit=excluded.revisit""", (identity, stamp, reason, receipt.attempts, *cost, revisit))

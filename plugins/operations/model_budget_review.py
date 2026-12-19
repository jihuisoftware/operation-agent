"""Local, topic-scoped budget evidence. A recheck never dispatches a provider request."""
from datetime import date
from decimal import Decimal

from .model_budget_ledger import prefix, topic_id, totals
from .model_budget_recovery import recover
from .policy import local_day

PAGE_SIZE = 20


def _day(store, requested):
    if requested is None:
        return local_day(store.policy()[1], getattr(store, "execution_now", None))
    try:
        if isinstance(requested, str) and date.fromisoformat(requested).isoformat() == requested:
            return requested
    except ValueError as exc:
        raise ValueError("请使用完整的计费日期") from exc
    raise ValueError("请使用完整的计费日期")


def _amounts(db, source, args):
    known = {}
    for row in db.execute("SELECT c.currency,c.amount" + source + " AND c.amount IS NOT NULL", args):
        currency = row["currency"]
        known[currency] = known.get(currency, Decimal(0)) + Decimal(str(row["amount"]))
    return {currency: format(amount, "f") for currency, amount in sorted(known.items())}


def _summary(store, db, day, source, args):
    # Multiple provider attempts can have a combined token count but only a final response price.
    count, missing = db.execute("""SELECT count(*),count(*) FILTER (
                                WHERE c.amount IS NULL OR c.attempts>1)""" + source, args).fetchone()
    return {**totals(store, db, day), "reservations": count, "missing_price": missing,
            "amounts": _amounts(db, source, args)}


def report(store, requested=None, page=0):
    if type(page) is not int or not 0 <= page <= 1_000_000:
        raise ValueError("无效的页码")
    day = _day(store, requested)
    name = prefix(store)
    args = (topic_id(store), day)
    source = f""" FROM {name}model_budget_usage u LEFT JOIN {name}model_budget_checks c ON c.id=u.id
                 WHERE u.exempt=0 AND u.topic_id=? AND u.day=?"""
    with store.connection() as db:
        db.execute("BEGIN")
        summary = _summary(store, db, day, source, args)
        items = db.execute("""SELECT u.id,u.state,u.tokens,c.reserved,c.checked,c.deadline,
                           coalesce(c.reason,'legacy') AS reason,c.attempts,c.amount,c.currency"""
                           + source + """ ORDER BY u.state='unknown' DESC,u.state='pending' DESC,u.rowid DESC
                           LIMIT ? OFFSET ?""", (*args, PAGE_SIZE, page * PAGE_SIZE)).fetchall()
        others = db.execute(f"""SELECT day,count(*) FROM {name}model_budget_usage
                             WHERE exempt=0 AND topic_id=? AND day!=? AND state='unknown'
                             GROUP BY day ORDER BY day DESC LIMIT 30""", args)
        return {"day": day, "summary": summary, "items": [dict(row) for row in items],
                "page": page, "has_more": (page + 1) * PAGE_SIZE < summary["reservations"],
                "other_days": [{"day": row[0], "unknown": row[1]} for row in others]}


def recheck(store, body):
    if (set(body) != {"id", "day"} or not isinstance(body["id"], str)
            or not 0 < len(body["id"]) <= 256 or not isinstance(body["day"], str)):
        raise ValueError("请选择原用量记录，不能手工填写用量或金额")
    identity = body["id"]
    day = _day(store, body["day"])
    name = prefix(store)
    with store.connection() as db:
        row = db.execute(f"""SELECT state FROM {name}model_budget_usage
                          WHERE topic_id=? AND day=? AND id=? AND exempt=0""",
                         (topic_id(store), day, identity)).fetchone()
        if not row or row[0] == "pending":
            raise ValueError("记录不属于当前主题和日期，或仍在等待回执")
    recover(store, identity=identity)
    with store.connection() as db:
        result = db.execute(f"""SELECT state,tokens FROM {name}model_budget_usage
                             WHERE topic_id=? AND day=? AND id=? AND exempt=0""",
                            (topic_id(store), day, identity)).fetchone()
        return dict(result)

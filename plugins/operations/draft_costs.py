"""Group receipts by the production run and explicit designer jobs; no invented prices."""

from collections import defaultdict
import json
from .model_budget_ledger import known_tokens, prefix, topic_id
from .model_budget_receipts import price


def summary(store, identity):
    with store.connection() as db:
        row = db.execute(
            "SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)
        ).fetchone()
        if not row:
            raise ValueError("未找到本主题稿件")
        source = json.loads(row[0])
        rows = db.execute(
            """SELECT kind,data FROM events WHERE kind IN ('usage','cover_usage','image_usage','model_call')
          AND (json_extract(data,'$.run_id')=? OR json_extract(data,'$.manuscript')=?
          OR json_extract(data,'$.visual_set_id')=?) ORDER BY id""",
            (
                source.get("run_id") or None,
                identity,
                source.get("visual_set_id") or None,
            ),
        )
        calls = {}
        for kind, raw in rows:
            item = json.loads(raw)
            key = item.get("budget_id") or item.get("attempt_id")
            if not key:
                continue
            if kind == "model_call":
                calls.setdefault(key, {"lane": "unknown"})
            else:
                calls[key] = {
                    **item,
                    "lane": "image"
                    if kind == "image_usage"
                    else item.get("lane", "text"),
                }
        ledger = db.execute(
            f"""SELECT u.id,u.tokens,u.state,c.amount,c.currency,c.attempts
            FROM {prefix(store)}model_budget_usage u LEFT JOIN {prefix(store)}model_budget_checks c ON c.id=u.id
            WHERE u.topic_id=? AND u.id IN (SELECT value FROM json_each(?))""",
            (topic_id(store), json.dumps(list(calls))),
        )
        paid = {row["id"]: row for row in ledger}
    totals = defaultdict(float)
    groups = {}
    for key, call in calls.items():
        receipt = paid.get(key)
        value = receipt["tokens"] if receipt else known_tokens(call.get("tokens"))
        line = groups.setdefault(
            call["lane"], dict(calls=0, tokens=0, unknown=0, missing_price=0)
        )
        line["calls"] += 1
        if value is None or (receipt and receipt["state"] != "confirmed"):
            line["unknown"] += 1
        line["tokens"] += value or 0
        amount, currency = price(call)
        if receipt and receipt["amount"] is not None:
            amount, currency = receipt["amount"], receipt["currency"]
        if amount is not None:
            totals[currency] += amount
            if receipt and (receipt["attempts"] or 0) > 1:
                line["missing_price"] += 1
        else:
            line["missing_price"] += 1
    return dict(groups=groups, totals=dict(totals))

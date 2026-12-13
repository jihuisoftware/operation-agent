"""Group receipts by the production run and explicit designer jobs; no invented prices."""

from collections import defaultdict
import json
import math
from .model_budget_ledger import known_tokens, prefix, topic_id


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
            f"""SELECT id,tokens FROM {prefix(store)}model_budget_usage WHERE topic_id=? AND state='confirmed'
            AND id IN (SELECT value FROM json_each(?))""",
            (topic_id(store), json.dumps(list(calls))),
        )
        paid = dict(ledger)
    totals = defaultdict(float)
    groups = {}
    for key, call in calls.items():
        value = paid.get(key, known_tokens(call.get("tokens")))
        line = groups.setdefault(
            call["lane"], dict(calls=0, tokens=0, unknown=0, missing_price=0)
        )
        line["calls"] += 1
        if value is None:
            line["unknown"] += 1
        else:
            line["tokens"] += value
        price = call.get("cost")
        currency = call.get("currency")
        if (
            isinstance(currency, str)
            and currency
            and type(price) in (float, int)
            and math.isfinite(price)
            and price >= 0
        ):
            totals[currency] += price
        else:
            line["missing_price"] += 1
    return dict(groups=groups, totals=dict(totals))

"""Attribute model spend to scoped operations runs. Never infer ownership from timestamps."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

from .manual import LABELS
from .model_budget_ledger import known_tokens, prefix, topic_id
from .model_budget_receipts import price
from .run_scope import unfinished


def budget_receipts(store, db, identities):
    name = prefix(store)
    keys = json.dumps(list(identities))
    rows = db.execute(f"SELECT u.id,u.state,u.tokens,u.exempt,c.amount,c.currency,c.attempts FROM {name}model_budget_usage u "
                      f"LEFT JOIN {name}model_budget_checks c ON c.id=u.id "
                      "WHERE u.topic_id=? AND u.id IN (SELECT value FROM json_each(?))",
                      (topic_id(store), keys))
    receipts = {row["id"]: row for row in rows}
    # Inspect original claims across the topic, even if the view includes only one
    # run. An explicit conflict must not fall back to the response's token copy.
    conflicts = db.execute("""SELECT json_extract(data,'$.budget_id') FROM events
        WHERE kind='model_call' AND json_extract(data,'$.budget_id') IN (SELECT value FROM json_each(?))
        GROUP BY json_extract(data,'$.budget_id')
        HAVING count(DISTINCT json_array(json_extract(data,'$.run_id'),json_extract(data,'$.role')))>1""",
        (keys,))
    for identity, in conflicts:
        receipts[identity] = None
    return receipts


def attempt_details(store, ids, *, routes=False):
    if not ids or not store.usage_db_path:
        return {}
    # The detailed runtime ledger is optional after a restore. Don't create it or
    # follow a path from archived evidence when rendering a historical report.
    uri = Path(store.usage_db_path).resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            route_columns = """,min(c.model) AS model,max(c.model) AS last_model,
                                min(c.provider) AS provider,max(c.provider) AS last_provider""" if routes else ""
            rows = db.execute(f"""
                SELECT t.id,t.run_id,count(*) AS attempts,
                       sum(c.error_type!='') AS errors,
                       sum(c.total_tokens) AS tokens,sum(c.prompt_tokens) AS prompt,
                       sum(c.cache_read_tokens) AS reads,sum(c.cache_write_tokens) AS writes,
                       sum(c.output_tokens) AS output{route_columns}
                FROM token_usage_tasks t JOIN token_usage_calls c ON c.task_id=t.id
                WHERE t.business_id=? AND t.topic_id=? AND t.id IN (SELECT value FROM json_each(?))
                GROUP BY t.id""", ((store.scope or {}).get("business_id", ""), topic_id(store),
                                   json.dumps(list(ids))))
            return {row["id"]: row for row in rows}
    except sqlite3.Error:
        return {}


def _amounts(costs, divisor=1):
    return "、".join(f"{number(amount / divisor)} {unit}" for unit, amount in sorted(costs.items()))


def number(value):
    if not value:
        return "0"
    if value.as_tuple().exponent < -8:
        return format(value, ".8g")
    return format(value.normalize(), "f")


@dataclass
class Stage:
    runs: set = field(default_factory=set)
    costs: dict = field(default_factory=lambda: defaultdict(Decimal))
    tokens: int = 0
    incomplete: bool = False
    unpriced: bool = False
    images: int = 0
    attempts: int = 0
    errors: int = 0
    prompt: int = 0
    reads: int = 0
    writes: int = 0
    output: int = 0
    missing_details: bool = False

    def charge(self, tokens, complete, amount, currency, attempts):
        self.tokens += tokens
        self.incomplete |= not complete
        if amount is not None:
            self.costs[currency] += Decimal(str(amount))
        # The returned price only covers the last response, even if every
        # provider attempt left a token receipt.
        self.unpriced |= amount is None or attempts > 1

    def model(self, run, receipt, details):
        if receipt is None:
            self.incomplete = self.unpriced = self.missing_details = True
            return
        count = receipt["attempts"] or 0
        tokens = receipt["tokens"]
        self.charge(tokens, receipt["state"] == "confirmed", receipt["amount"], receipt["currency"], count)
        if (not details or details["run_id"] != run or details["attempts"] != count
                or (details["tokens"] or 0) != tokens):
            self.missing_details = True
            return
        self.attempts += count
        self.errors += details["errors"]
        if (details["prompt"] or 0) + (details["output"] or 0) != tokens:
            self.missing_details = True
            return
        self.prompt += details["prompt"] or 0
        self.reads += details["reads"] or 0
        self.writes += details["writes"] or 0
        self.output += details["output"] or 0

    def image(self, data):
        self.images += 1
        tokens = known_tokens(data.get("tokens"))
        self.charge(tokens if tokens is not None else data.get("known_tokens", 0),
                    tokens is not None, *price(data), data.get("attempts", 1))

    def line(self, label, completed):
        parts = [f"{label} · 完成 {completed}/{len(self.runs)} 次"]
        if self.tokens or not self.incomplete:
            parts.append(f"已知 {self.tokens:,} Token")
        if self.attempts:
            parts.append(f"已记录文字与视觉请求 {self.attempts} 次，其中报错 {self.errors} 次")
        if self.missing_details:
            parts.append("请求明细不全")
        elif self.attempts and not self.incomplete:
            parts.append(f"输入 {self.prompt:,}（含缓存读取 {self.reads:,}、写入 {self.writes:,}），输出 {self.output:,}")
        if self.images:
            parts.append(f"图像生成 {self.images} 次")
        if self.costs:
            parts.append("已知费用 " + _amounts(self.costs))
        if self.unpriced:
            parts.append("费用待核对")
        if self.incomplete:
            parts.append("用量待核对")
        elif completed:
            mean = f"每次完成平均 {number(Decimal(self.tokens) / completed)} Token"
            if not self.unpriced:
                mean += "，" + _amounts(self.costs, completed)
            parts.append(mean)
        return "- " + "，".join(parts)


def _role_events(db, day, groups):
    from .run_scope import CALL_KINDS, model_role

    rows = db.execute("""SELECT e.kind,e.data FROM events e LEFT JOIN runs r
                        ON e.kind IN ('image_call','image_usage') AND r.id=json_extract(e.data,'$.run_id')
                     WHERE e.kind IN (SELECT value FROM json_each(?))
                       AND coalesce(r.day,json_extract(e.data,'$.day'))=? ORDER BY e.id""",
                      (json.dumps(CALL_KINDS), day))
    budgets, images = {}, {}
    for kind, raw in rows:
        data = json.loads(raw)
        role = model_role(kind, data.get("role"))
        run = data.get("run_id")
        if role == "image" and data.get("attempt_id"):
            key = (run, data.get("visual_set_id"), data["attempt_id"])
            if kind == "image_usage" or key not in images:
                images[key] = data
        elif role != "image" and data.get("budget_id"):
            # One reservation covers the initial request and every tool follow-up.
            budgets.setdefault(data["budget_id"], (run, role))
        else:
            # Don't assign a legacy event to a nearby reservation by time or amount.
            groups[role].incomplete = groups[role].unpriced = True
    for data in images.values():
        groups["image"].image(data)
    return budgets


def usage_fields(group):
    item = {"tokens": group.tokens if group.tokens or not group.incomplete else None,
            "incomplete": group.incomplete, "unpriced": group.unpriced,
            "costs": {unit: number(value) for unit, value in sorted(group.costs.items())}}
    if group.attempts and not group.missing_details:
        item.update(attempts=group.attempts, errors=group.errors)
        if not group.incomplete:
            item.update(prompt=group.prompt, output=group.output, cache_read=group.reads, cache_write=group.writes)
    return item


def by_role(store, day):
    groups = defaultdict(Stage)
    with store.connection() as db:
        db.execute("BEGIN")
        budgets = _role_events(db, day, groups)
        receipts = budget_receipts(store, db, budgets)
    details = attempt_details(store, receipts)
    for identity, (run, role) in budgets.items():
        groups[role].model(run or identity, receipts.get(identity), details.get(identity))
    scope = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]} if store.scope else None
    return {"day": day, "scope": scope, "items": [{"role": k, **usage_fields(groups[k])} for k in sorted(groups)]}


def lines(scope, receipts):
    runs = {row["id"]: row for row in scope.runs}
    groups = defaultdict(Stage)
    details = attempt_details(scope.store, receipts)
    seen, images = set(), {}
    for event in scope.events:
        kind = event["kind"]
        if kind not in {"model_call", "usage", "image_call", "image_usage"}:
            continue
        data = json.loads(event["data"])
        run = data.get("run_id")
        if run not in runs:
            continue
        stage = groups[runs[run]["stage"]]
        stage.runs.add(run)
        if kind.startswith("image_") and data.get("attempt_id"):
            key = (run, data.get("visual_set_id"), data["attempt_id"])
            if key not in images or kind == "image_usage":
                images[key] = data
        elif identity := data.get("budget_id"):
            if identity not in seen:
                seen.add(identity)
                stage.model(run, receipts.get(identity), details.get(identity))
        else:
            # Legacy events cannot safely be paired by their order in a batch.
            stage.incomplete = stage.unpriced = True
    for (run, _, _), data in images.items():
        groups[runs[run]["stage"]].image(data)
    if not groups:
        return []
    output = ["", "## 每次完成任务的模型消耗", "",
              "按有调用记录的运营步骤统计。总消耗含失败、中断和图像生成，除以完成次数得到平均值。输入和输出只统计文字与视觉请求。", ""]
    for key, stage in groups.items():
        completed = sum(runs[run]["state"] == "completed" for run in stage.runs)
        if any(unfinished(runs[run]) for run in stage.runs):
            stage.incomplete = stage.unpriced = True
        output.append(stage.line(LABELS.get(key, "其他步骤"), completed))
    return output

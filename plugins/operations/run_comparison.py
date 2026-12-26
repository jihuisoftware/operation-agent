"""Read two same-topic, same-stage groups from one snapshot, without dispatching work."""
from decimal import Decimal
import json

from . import run_groups, run_outputs
from .run_receipts import Ledger, signals_for
from .run_scope import unfinished
from .task_consumption import attempt_details, budget_receipts, number


def _stamp(row):
    return {field: row[field] for field in ("id", "day", "version", "started")}


def _percent(value):
    if value is None:
        return None
    percent = value * 100
    return number(round(percent, 2) or percent)


def _output_errors(db, ids):
    # A decoding or validation receipt may carry private diagnostics. Only count
    # affected requests, including errors subsequently repaired in the same run.
    return db.execute("""SELECT count(DISTINCT coalesce(json_extract(data,'$.budget_id'),id))
        FROM events WHERE kind IN ('model_output_error','writing_output_error')
        AND json_extract(data,'$.run_id') IN (SELECT value FROM json_each(?))""",
        (json.dumps(list(ids)),)).fetchone()[0]


def _route(detail):
    if not detail or detail["model"] != detail["last_model"] or detail["provider"] != detail["last_provider"]:
        return None
    route = (detail["provider"], detail["model"])
    if any(not value.strip() or value.lower() in ("unknown", "default") for value in route):
        return None
    return route


class Sample:
    def __init__(self, db, rows):
        self.rows = rows
        self.ledger = Ledger(rows, None)
        self.stage, = self.ledger.stages.values()
        self.signals = signals_for(db, self.ledger)
        self.errors = _output_errors(db, self.ledger.by_id)
        self.output = run_outputs.Outputs(db, rows[0]["stage"], rows)
        self.done = self.stage.states["completed"]
        self.open = any(unfinished(row) for row in rows)
        self.rate = None if self.open else Decimal(self.done) / len(rows)

    def measure(self, receipts, details):
        self.signals.project(self.ledger, receipts, details)
        total = self.ledger.total
        self.without_usage = len(self.rows) - len(total.runs)
        self.routes = self._routes(details)
        self.tokens_each = None
        self.costs_each = None
        if self.done and not self.open and not self.without_usage and not total.incomplete:
            self.tokens_each = Decimal(total.tokens) / self.done
            if not total.unpriced and total.costs:
                self.costs_each = {unit: cost / self.done for unit, cost in total.costs.items()}

    def _routes(self, details):
        total = self.ledger.total
        if self.without_usage or total.missing_details or total.images or total.incomplete:
            return None
        routes = {}
        for (_, key), entry in self.signals.models.items():
            route = _route(details.get(key))
            if not route or routes.setdefault(entry["role"], route) != route:
                return None
        return routes or None

    def view(self):
        return {
            **_stamp(self.rows[0]), "attempts": len(self.rows), "completed": self.done, "rate": _percent(self.rate),
            "output_errors": self.errors, "without_usage": self.without_usage, "output": self.output.view(),
            **self.stage.fields(),
            "tokens_each": number(self.tokens_each) if self.tokens_each is not None else None,
            "costs_each": {k: number(v) for k, v in sorted(self.costs_each.items())} if self.costs_each else None,
        }


def _flags(previous, current):
    samples = (previous, current)
    yield from run_outputs.flags(previous.output, current.output)
    if any(s.open for s in samples):
        yield "running"
    if any(s.stage.states.keys() & {"paused", "needs_attention", "other"} for s in samples):
        yield "unresolved"
    if any(not s.done for s in samples):
        yield "no_completion"
    if any(s.without_usage for s in samples):
        yield "untracked"
    if any(s.ledger.total.incomplete for s in samples):
        yield "unconfirmed"
    if previous.rows[0]["version"] != current.rows[0]["version"]:
        yield "plan_changed"
    if previous.rows[-1]["seq"] >= current.rows[0]["seq"]:
        yield "overlap"
    if current.stage.roles.keys() != previous.stage.roles.keys():
        yield "roles_changed"
    if current.rate is not None and previous.rate is not None and current.rate < previous.rate:
        yield "lower_completion"
    if current.done and previous.done and current.errors * previous.done > previous.errors * current.done:
        yield "more_output_errors"


def _change(previous, current):
    flags = list(_flags(previous, current))
    routes = "unknown"
    if current.routes and previous.routes:
        routes = "same" if current.routes == previous.routes else "changed"
    change = {"completion_points": None, "tokens_each": None, "costs_each": None, "routes": routes, "flags": flags}
    change["inputs"] = run_outputs.inputs(previous.output, current.output)
    if current.rate is not None and previous.rate is not None:
        change["completion_points"] = _percent(current.rate - previous.rate)
    comparable = not flags and routes == "same"
    if comparable:
        change["tokens_each"] = number(current.tokens_each - previous.tokens_each)
    if previous.ledger.total.unpriced or current.ledger.total.unpriced:
        flags.append("unpriced")
    elif previous.ledger.total.costs.keys() != current.ledger.total.costs.keys():
        flags.append("currencies")
    elif comparable and previous.costs_each and current.costs_each:
        change["costs_each"] = {unit: number(current.costs_each[unit] - previous.costs_each[unit])
                                for unit in sorted(current.costs_each)}
    return change


def compare(store, identity, baseline="", before=""):
    with store.connection() as db:
        db.execute("BEGIN")
        rows = run_groups.stage_group(db, identity)
        first = rows[0]
        cursor = run_groups.cursor(db, first, before)
        choices, more = run_groups.previous_page(db, cursor)
        if baseline and baseline not in {row["id"] for row in choices}:
            raise KeyError("请选择当前步骤的历史对照批次")
        current = Sample(db, rows)
        samples = [current]
        if choices:
            samples.append(Sample(db, run_groups.stage_group(db, baseline or choices[0]["id"])))
        keys = set().union(*(s.signals.owners for s in samples))
        receipts = budget_receipts(store, db, keys)
    details = attempt_details(store, receipts, routes=True)
    for sample in samples:
        sample.measure(receipts, details)
    scope = store.scope or {}
    return {
        "scope": {"business_id": scope.get("business_id", ""), "topic_id": scope.get("id", "")},
        "anchor": identity, "stage": first["stage"], "family": run_groups.family(first),
        "choices": [_stamp(row) for row in choices], "more": more, "current": current.view(),
        "previous": samples[1].view() if choices else None,
        "change": _change(samples[1], current) if choices else None,
    }

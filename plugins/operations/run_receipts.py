"""Read-only execution receipts. Link by run and reservation, never by timestamps or model text."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json

from .manual import LABELS
from . import agent_receipts
from .run_scope import CALL_FILTER, model_role
from .task_consumption import Stage, attempt_details, budget_receipts, usage_fields

STATES = {"running", "completed", "skipped", "needs_attention", "paused", "interrupted", "failed", "cancelled"}
SCHEDULED = ("daily:", "poll:", "operator:")


def _manual_slot(row, declared, by_id, pairs):
    slot = row["slot"]
    if slot in declared:
        return slot
    # Only recognise suffixes emitted by the retry and resume handlers. A user
    # request ID can itself contain colons, percent signs or underscores.
    base, _, attempt = slot.rpartition(":resume:")
    if attempt.isdecimal() and (base, row["stage"]) in pairs:
        slot = base
    base, _, parent = slot.rpartition(":retry:")
    original = by_id.get(parent)
    if original and original["stage"] == row["stage"] and original["slot"].split(":retry:", 1)[0] == base:
        return base
    return slot


def _group(db, identity):
    anchor = db.execute("SELECT id,day,stage,slot,version,state FROM runs WHERE id=?", (identity,)).fetchone()
    if not anchor:
        raise KeyError("原始任务不存在或不属于当前主题")
    day, version = anchor["day"], anchor["version"]
    slot = anchor["slot"]
    if not slot.startswith((*SCHEDULED, "manual:")):
        return anchor, "single", [anchor]
    rows = db.execute("SELECT id,stage,slot,state FROM runs WHERE day=? AND version=? ORDER BY rowid",
                      (day, version)).fetchall()
    if slot.startswith(SCHEDULED):
        return anchor, "scheduled", [row for row in rows if row["slot"].startswith(SCHEDULED)]
    declared = {r[0] for r in db.execute("SELECT id FROM objects WHERE kind='manual_run' AND json_extract(data,'$.day')=?",
                                        (day,))}
    by_id = {r["id"]: r for r in rows}
    pairs = {(r["slot"], r["stage"]) for r in rows}
    batch = _manual_slot(anchor, declared, by_id, pairs)
    return anchor, "manual", [r for r in rows if _manual_slot(r, declared, by_id, pairs) == batch]


def _stage(row):
    name = row["stage"]
    if name in LABELS:
        return name
    return "custom" if name.startswith("custom_") else "other"


def _state(row):
    return row["state"] if row["state"] in STATES else "other"


@dataclass
class Meter(Stage):
    requests: int = 0
    followups: int = 0
    pending: int = 0
    exempt: int = 0

    def fields(self):
        return dict(usage_fields(self), requests=self.requests, followups=self.followups, exempt=self.exempt,
                    images=self.images, pending=self.pending, missing_details=self.missing_details)

    def reservation(self, run, receipt, details, followups):
        self.requests += 1 + followups
        self.followups += followups
        if receipt:
            self.pending += int(receipt["state"] == "pending")
            if receipt["exempt"]:
                self.exempt += 1 + followups
        self.model(run, receipt, details)


@dataclass
class Group:
    totals: Meter = field(default_factory=Meter)
    roles: dict = field(default_factory=lambda: defaultdict(Meter))
    states: Counter = field(default_factory=Counter)

    def fields(self):
        return {"states": dict(self.states), "usage": self.totals.fields() if self.roles else None,
                "roles": [dict(self.roles[k].fields(), role=k) for k in sorted(self.roles)]}


class Ledger:
    def __init__(self, rows, identity):
        self.anchor = identity
        self.by_id = {}
        self.stages = defaultdict(Group)
        self.selected = Group()
        self.turns = {}
        self.total = Meter()
        for row in rows:
            group = self.stages[_stage(row)]
            group.states[_state(row)] += 1
            self.by_id[row["id"]] = group
            if row["id"] == identity:
                self.selected.states[_state(row)] += 1

    def meters(self, run, role):
        yield self.total
        group = self.by_id[run]
        yield group.totals
        yield group.roles[role]
        if run == self.anchor:
            yield self.selected.totals
            yield self.selected.roles[role]

    def result(self, store, anchor, group, records):
        scope = store.scope or {}
        return {
            "scope": {"business_id": scope.get("business_id", ""), "topic_id": scope.get("id", "")},
            "version": anchor["version"], "day": anchor["day"], "group": group,
            "run": dict(self.selected.fields(), id=self.anchor, stage=_stage(anchor), state=_state(anchor),
                        **agent_receipts.project(records, self.turns)),
            "total": self.total.fields() if self.total.requests else None,
            "stages": [dict(data.fields(), stage=name) for name, data in self.stages.items()],
        }


@dataclass
class Signals:
    models: dict = field(default_factory=dict)
    images: dict = field(default_factory=dict)
    legacy: dict = field(default_factory=lambda: defaultdict(Counter))
    owners: set = field(default_factory=set)

    def add(self, kind, data):
        run = data["run_id"]
        role = model_role(kind, data.get("role"))
        if kind.startswith("image_"):
            attempt = data.get("attempt_id")
            if attempt:
                key = (run, data.get("visual_set_id"), attempt)
                if kind == "image_usage" or key not in self.images:
                    self.images[key] = data
            else:
                self.legacy[run, role][kind] += 1
            return
        key = data.get("budget_id")
        if not isinstance(key, str) or not key:
            self.legacy[run, role][kind] += data.get("count", 1) if kind == "agent_followups" else 1
            return
        entry = self.models.setdefault((run, key), {"role": role, "initial": False, "extra": 0})
        if kind == "model_call":
            self.owners.add(key)
            entry.update(role=role, initial=True)
        elif kind == "agent_followups":
            entry["extra"] = max(entry["extra"], data["count"])

    def project(self, ledger, receipts, details):
        for (run, key), entry in self.models.items():
            detail = details.get(key)
            valid = entry["initial"] and (not detail or detail["run_id"] == run)
            if run == ledger.anchor and entry["initial"]:
                turn = Meter()
                turn.reservation(run, receipts.get(key) if valid else None, detail, entry["extra"])
                ledger.turns[key] = (entry["role"], turn.fields())
            for meter in ledger.meters(run, entry["role"]):
                meter.reservation(run, receipts.get(key) if valid else None, detail, entry["extra"])
        for (run, _, _), data in self.images.items():
            for meter in ledger.meters(run, "image"):
                meter.requests += 1
                meter.image(data)
        for (run, role), counts in self.legacy.items():
            for meter in ledger.meters(run, role):
                extra = counts["agent_followups"]
                meter.followups += extra
                meter.requests += max(counts["model_call"] + counts["image_call"],
                                      counts["usage"] + counts["image_usage"]) + extra
                meter.incomplete = meter.unpriced = True


def read(store, identity):
    signals = Signals()
    with store.connection() as db:
        db.execute("BEGIN")
        anchor, group, rows = _group(db, identity)
        ledger = Ledger(rows, identity)
        events = db.execute(f"""SELECT kind,data FROM events WHERE {CALL_FILTER}
            AND json_extract(data,'$.run_id') IN (SELECT value FROM json_each(?)) ORDER BY id""",
                            (json.dumps(list(ledger.by_id)),))
        for kind, data in events:
            signals.add(kind, json.loads(data))
        receipts = budget_receipts(store, db, signals.owners)
        records = agent_receipts.records(db, identity)
    signals.project(ledger, receipts, attempt_details(store, receipts))
    return ledger.result(store, anchor, group, records)

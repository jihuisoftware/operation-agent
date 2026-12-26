"""Reuse independent long-document requests only after revalidating both public revisions."""

import hashlib
import json
import re

from . import agent_evidence, model_fingerprint
from .organization_reuse import FIELDS, RULE, STALE, SourcePlan, record
from .policy import now_iso
from .source_documents import requires_repair
from .store import encoded


def _digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def _position(piece):
    return int(piece["id"].rsplit(":", 1)[1])


def _proof(batch, segment, row):
    fields = {k: row[k] for k in FIELDS if k in row}
    return _digest([batch, segment, fields])


def _parts(db, policy, source, pieces):
    from .organization_segments import checkpoint_id

    keys = {checkpoint_id(policy, p): p["id"] for p in pieces}
    rows = db.execute(
        """SELECT id,data FROM objects WHERE kind='organization_part'
                         AND id IN (SELECT value FROM json_each(?))""",
        (json.dumps(list(keys)),),
    )
    parts = {}
    for key, raw in rows:
        row = json.loads(raw)
        if row.get("source_id") == source["id"] and row.get("segment_id") == keys[key]:
            parts[keys[key]] = row
    return parts


def _public(source):
    return (
        not source.get("debug_id")
        and source.get("state") == "read"
        and not requires_repair(source)
        and source.get("organization_protocol") == RULE
        and bool(source.get("url"))
    )


def _batch_key(scope, route, source, instruction, data, pieces):
    # The provider gets the original IDs. Only our private comparison substitutes
    # document positions, keeping the full ordered group and effective context.
    rows = [{**row, "id": _position(piece)} for row, piece in zip(data["sources"], pieces, strict=True)]
    normalized = {**data, "sources": rows, "expected_source_ids": [row["id"] for row in rows]}
    meta = [
        source.get(k)
        for k in (
            "url",
            "title",
            "author",
            "published_at",
            "document_version",
            "organization_protocol",
            "document_language",
        )
    ]
    return _digest(["organization-group-v1", scope, route, meta, instruction, normalized])


def _copy(row, batch, previous_id):
    from .organization_formats import normalize_row

    if (
        not row
        or row.get("format_incomplete")
        or row.get("batch_proof") != _proof(batch, row["segment_id"], row)
    ):
        return None
    fields = {k: row[k] for k in FIELDS if k in row}
    text = encoded(fields)
    if previous_id in text or re.search(r":part:[0-9a-f]{64}:\d+", text):
        return None
    # Normalize the projected fields again before they can enter a new merge.
    clean = normalize_row({"source_id": previous_id, **fields})
    if clean.get("format_incomplete") or any(
        clean.get(k) != v for k, v in fields.items() if k != "format_warnings"
    ):
        return None
    return fields


class SegmentPlan(SourcePlan):
    def __init__(self, store, policy, day, version, source, pieces):
        from .organization_segments import PROTOCOL

        super().__init__(store, policy, version, [source])
        self.day = day
        self.source = source
        self.by_id = {piece["id"]: piece for piece in pieces}
        self.copies = {}
        self.batches = []
        self.originals = {}
        self.previous = {}
        self.prior = source.get("previous_url_source_id")
        self.enabled = (
            _public(source)
            and not getattr(store, "debug_id", None)
            and not getattr(store, "flow_inputs", None)
        )
        self.route = model_fingerprint.fingerprint("text") if self.enabled else None
        scope = store.scope or {}
        with store.connection() as db:
            db.execute("BEGIN")
            self.begin(db)
            self.scope = [
                PROTOCOL,
                version,
                self.binding,
                str(store.workspace.root if store.workspace else store.path),
                *(scope.get(k) for k in ("business_id", "id", "account", "run_epoch")),
            ]
            self.complete = _parts(db, policy, source, pieces)
            if (
                self.enabled
                and isinstance(self.prior, str)
                and self.prior
                and self.prior != source["id"]
                and source.get("read_outcome") == "changed"
            ):
                self._previous(db)

    def _previous(self, db):
        from .organization_segments import checkpoint_id, segments

        try:
            _, key = agent_evidence.eligible_source(db, self.policy, self.prior)
        except ValueError:
            return
        prior = record(db, self.policy, self.version, key)
        if not prior or prior.source["id"] != self.prior or prior.total <= 1:
            return
        # An unchanged day points directly at the classification that produced the parts.
        # Never traverse arbitrary chains or infer an ancestor from similar content.
        base = record(db, self.policy, self.version, prior.original) if prior.original else prior
        if (
            not base
            or base.original
            or base.signature != prior.signature
            or base.total != prior.total
            or base.fields != prior.fields
            or any(not _public(r.source) or r.source["url"] != self.source["url"] for r in (prior, base))
        ):
            return
        self.lineage = (prior,) if base is prior else (prior, base)
        source = base.source
        pieces = segments(source)
        rows = _parts(db, self.policy, source, pieces)
        self.previous = {
            _position(p): (checkpoint_id(self.policy, p), rows[p["id"]]) for p in pieces if p["id"] in rows
        }

    def _check_prior(self, db):
        for saved in self.lineage:
            if record(db, self.policy, self.version, saved.key) != saved:
                raise ValueError(STALE)
        rows = db.execute(
            """SELECT id,data FROM objects WHERE kind='organization_part'
                             AND id IN (SELECT value FROM json_each(?))""",
            (json.dumps(list(self.originals)),),
        )
        if {name: json.loads(raw) for name, raw in rows} != self.originals:
            raise ValueError(STALE)

    def validate(self, db):
        super().validate(db)
        if self.copies:
            self._check_prior(db)

    def check(self):
        from .plan_controls import check_cancelled

        check_cancelled(self.store)
        if self.enabled and model_fingerprint.fingerprint("text") != self.route:
            raise ValueError(STALE)
        with self.store.connection() as db:
            db.execute("BEGIN")
            self.validate(db)

    def prepare(self, instruction, group):
        from .operator_research import memory_input
        from .organization_segments import request_data

        data = request_data(self.policy, group)
        if not self.enabled:
            return data, None
        prepared = memory_input(self.store, self.day, instruction, data)
        return prepared, _batch_key(self.scope, self.route, self.source, instruction, prepared, group)

    def inherit(self, instruction, groups):
        if not self.previous:
            return
        for group in groups:
            if any(piece["id"] in self.complete for piece in group):
                continue
            _, batch = self.prepare(instruction, group)
            self._match(instruction, group, batch)

    def _match(self, instruction, group, batch):
        originals, copies = {}, {}
        for piece in group:
            key, old = self.previous.get(_position(piece), (None, None))
            fields = _copy(old, batch, self.lineage[-1].source["id"])
            if fields is None:
                return
            originals[key] = old
            copies[piece["id"]] = self.part(piece, fields, batch, reused=True)
        self.originals.update(originals)
        self.copies.update(copies)
        self.complete.update(copies)
        self.batches.append((instruction, group, batch))

    def confirm(self):
        self.check()
        if self.copies and (
            getattr(self.store, "flow_inputs", None) or getattr(self.store, "debug_id", None)
        ):
            raise ValueError(STALE)
        for instruction, group, original in self.batches:
            _, current = self.prepare(instruction, group)
            if current != original:
                raise ValueError(STALE)

    def part(self, piece, row, batch, *, reused=False):
        value = {
            **row,
            "day": self.day,
            "source_id": self.source["id"],
            "segment_id": piece["id"],
            "created": now_iso(),
        }
        if batch:
            value["batch_proof"] = _proof(batch, piece["id"], row)
        if reused:
            value["reused"] = True
        return value

    def metrics(self):
        return {"reused_segments": len(self.copies), "reused_batches": len(self.batches)}

    def commit(self, db, kind):
        """New checkpoints and classifications must still have live evidence at commit."""
        self.validate(db)
        if kind != "organized_source":
            return
        from .organization_segments import checkpoint_id

        for segment, row in self.copies.items():
            key = checkpoint_id(self.policy, self.by_id[segment])
            db.execute(
                "INSERT OR IGNORE INTO objects VALUES (?, 'organization_part', ?, ?)",
                (key, encoded(self.store._record(row)), row["created"]),
            )

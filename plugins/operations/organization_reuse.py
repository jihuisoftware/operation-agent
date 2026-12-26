"""Reuse only complete, rule-matched evidence while preserving each source's identity."""

import hashlib
import json
from dataclasses import dataclass

from . import agent_evidence
from .collection_validation import canonical_url
from .source_documents import requires_repair
from .store import encoded

RULE = "zh-evidence-v1"
FIELDS = (
    "category",
    "relevant",
    "summary",
    "facts",
    "opinions",
    "uncertainties",
    "keywords",
    "format_warnings",
)


def signature(policy, source):
    if not source.get("url") or not source.get("text") or requires_repair(source):
        return None
    try:
        url = canonical_url(source["url"])
    except ValueError:
        return None
    from .organization import INSTRUCTION, CATEGORIES
    from .organization_segments import PROTOCOL

    return hashlib.sha256(
        encoded(
            [
                RULE,
                PROTOCOL,
                INSTRUCTION,
                CATEGORIES,
                policy["topic"],
                url,
                source["text"],
                source.get("text_revision"),
                source.get("title"),
                source.get("published_at"),
                source.get("author"),
                source.get("document_version"),
            ]
        ).encode()
    ).hexdigest()


STALE = "来源、整理依据或运营规则已变化，请重新整理"


@dataclass(frozen=True)
class Record:
    key: str
    source: dict
    fields: dict
    signature: str
    total: int
    original: str | None


def record(db, policy, version, key):
    """Resolve an exact, live classification. Archived copies confer no read permission."""
    from .organization_formats import normalize_row

    if not isinstance(key, str):
        return None
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='organized_source'", (key,)).fetchone()
    if not row:
        return None
    data = json.loads(row[0])
    coverage = data.get("coverage") or {}
    total = coverage.get("segments_total")
    if (
        not isinstance(data.get("source_id"), str)
        or data.get("source_signature") != key
        or data.get("scope_topic") != policy["topic"]
        or data.get("version") != version
        or data.get("debug_id")
        or data.get("format_incomplete")
        or not coverage.get("complete")
        or type(total) is not int
        or total < 1
        or total != coverage.get("segments_completed")
    ):
        return None
    fields = {k: data[k] for k in FIELDS if k in data}
    try:
        source, identity = agent_evidence.eligible_source(db, policy, data["source_id"])
        clean = normalize_row(data)
    except ValueError:
        return None
    if any(clean.get(k) != data.get(k) for k in FIELDS if k != "format_warnings"):
        return None
    stamp = signature(policy, source)
    if key != identity or not stamp or stamp != data.get("reuse_signature"):
        return None
    return Record(key, source, fields, stamp, total, data.get("reused_from"))


class SourcePlan:
    """Recheck the exact batch and business binding at the request and storage boundaries."""

    def __init__(self, store, policy, version, sources, origin=None):
        self.store, self.policy, self.version = store, policy, version
        self.sources, self.origin = sources, origin

    def begin(self, db):
        from .session_authority import revision

        self.binding = revision(db, "binding", self.store.scope["business_id"]) if self.store.workspace else 0
        self.validate(db)

    def validate(self, db):
        from .batch_cancellation import check
        from .business_run import active
        from .session_authority import revision
        from .web_control import scope_account

        check(self.store, db=db)
        if db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0] != self.version:
            raise ValueError(STALE)
        if self.store.workspace:
            scope = self.store.scope
            if (
                not active(self.store, db)
                or scope_account(self.store, db) != scope["account"]
                or revision(db, "binding", scope["business_id"]) != self.binding
            ):
                raise ValueError(STALE)
        for source in self.sources:
            self._current(db, source)
        if self.origin and record(db, self.policy, self.version, self.origin.key) != self.origin:
            raise ValueError(STALE)

    def _current(self, db, source):
        from .organization import material_id

        try:
            current, key = agent_evidence.eligible_source(
                db, self.policy, source["id"], debug_id=getattr(self.store, "debug_id", None)
            )
        except ValueError as exc:
            raise ValueError(STALE) from exc
        if key != material_id(self.policy, source) or any(
            current.get(k) != source.get(k)
            for k in (
                "previous_url_source_id",
                "read_outcome",
                "state",
                "document_version",
                "document_language",
                "truncated",
                "original_chars",
                "debug_id",
                "author",
                "text_revision",
            )
        ):
            raise ValueError(STALE)
        if self.origin and (
            current.get("debug_id")
            or getattr(self.store, "debug_id", None)
            or getattr(self.store, "flow_inputs", None)
            or signature(self.policy, current) != self.origin.signature
        ):
            raise ValueError(STALE)

    def commit(self, db, kind):
        self.validate(db)


def _originals(db, policy, version, stamps):
    if not stamps:
        return {}
    rows = db.execute(
        """SELECT id, json_extract(data, '$.reuse_signature') FROM objects
           WHERE kind='organized_source' AND json_extract(data,'$.reused_from') IS NULL
           AND json_extract(data,'$.reuse_signature') IN (SELECT value FROM json_each(?))
           ORDER BY created DESC""",
        (encoded(sorted(stamps)),),
    )
    found = {}
    for key, stamp in rows:
        if stamp not in found:
            origin = record(db, policy, version, key)
            if origin and not origin.original:
                found[stamp] = origin
    return found


def bind(store, policy, day, version, pending):
    from .organization import save_rows

    if not pending or getattr(store, "debug_id", None) or getattr(store, "flow_inputs", None):
        return pending, 0
    stamps = {s["id"]: signature(policy, s) for s in pending if not s.get("debug_id")}
    with store.connection() as db:
        db.execute("BEGIN")
        cache = _originals(db, policy, version, set(stamps.values()) - {None})
    remaining, reused = [], 0
    for source in pending:
        origin = cache.get(stamps.get(source["id"]))
        if not origin:
            remaining.append(source)
            continue
        plan = SourcePlan(store, policy, version, [source], origin)
        with store.connection() as db:
            db.execute("BEGIN")
            plan.begin(db)
        row = dict(origin.fields, source_id=source["id"], reused_from=origin.key)
        save_rows(store, policy, day, version, [source], [row], plan=plan, segments_total=origin.total)
        reused += 1
    return remaining, reused

"""Minimal production facts captured atomically when an operations stage ends."""

from collections import Counter
from decimal import Decimal
import json
import re

from .topic_value import COUNTS as TOPIC_COUNTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS run_outputs(
    run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    counts TEXT NOT NULL, input_signature TEXT, review_basis TEXT,
    text_score REAL, visual_score REAL);
CREATE INDEX IF NOT EXISTS run_briefs ON objects(json_extract(data,'$.run_id')) WHERE kind='brief';
CREATE INDEX IF NOT EXISTS run_topic_reuse ON events(json_extract(data,'$.run_id'))
WHERE kind IN ('topics_reused','topics_partial');
"""
FIELDS = {
    "research": ("attempted", "succeeded", "new", "failed", "duplicate_content"),
    "organize": ("total", "added", "organized", "usable", "reused", "format_incomplete", "pending"),
    "topics": ("sources", "candidates", "reused"),
    "content": ("generated", "reused", "ready", "reviewed", "approved"),
}


def _topic_brief(db, run):
    # Count only artifacts attributed to this run or explicitly reused without a new copy.
    rows = db.execute("""
        WITH selected(id) AS (
            SELECT id FROM objects WHERE kind='brief' AND json_extract(data,'$.run_id')=?
            UNION SELECT json_extract(data,'$.brief_id') FROM events WHERE kind IN ('topics_reused','topics_partial')
            AND json_extract(data,'$.run_id')=? AND json_extract(data,'$.day')=?
            AND json_extract(data,'$.brief_id')=json_extract(data,'$.reused_from')
            AND json_type(data,'$.applied_signature')='text'
        )
        SELECT id,json_array_length(data,'$.result.organized_evidence') AS sources,
               coalesce(json_array_length(data,'$.result.feedback_topics'),
                        json_array_length(data,'$.result.topics')) AS ordinary,
               CASE WHEN json_type(data,'$.result.creative_stamp')='text'
                    AND json_type(data,'$.result.creative_topics')='array'
                    THEN json_extract(data,'$.result.creative_topics') END AS cards,
               json_extract(data,'$.result.input_signature') AS signature,
               json_extract(data,'$.run_id') AS producer
        FROM objects WHERE id IN selected AND kind='brief'
        AND json_extract(data,'$.version')=? AND json_extract(data,'$.day')=?
        LIMIT 2""", (run["id"], run["id"], run["day"], run["version"], run["day"])).fetchall()
    return rows[0] if len(rows) == 1 and rows[0]["sources"] else None


def _topics(db, run):
    from .topic_value import counts

    row = _topic_brief(db, run)
    if not row:
        return None
    events = db.execute("""
        SELECT json_extract(data,'$.applied_signature'), json_extract(data,'$.input_signature')
        FROM events WHERE kind IN ('topics_reused','topics_partial')
        AND json_extract(data,'$.run_id')=? AND json_extract(data,'$.brief_id')=? LIMIT 2
    """, (run["id"], row["id"])).fetchall()
    signature = row["signature"]
    if row["producer"] != run["id"]:
        if not row["cards"] or len(events) != 1 or events[0][0] != signature:
            return None
        signature = events[0][1]
    extra = {}
    size = row["ordinary"]
    if row["cards"]:
        cards = json.loads(row["cards"])
        try:
            extra = counts(cards)
        except (KeyError, TypeError, AttributeError):
            # A malformed legacy artifact must not stop completion of the actual job.
            return None
        size = len(cards)
    if not size:
        return None
    return dict(candidates=size, sources=row["sources"], reused=size if events else 0, signature=signature, **extra)


def _score(review, key):
    scores = review.get("scores")
    value = scores.get(key) if isinstance(scores, dict) else None
    return value if type(value) in (int, float) and 0 <= value <= 100 else None


def _review(draft, result):
    from .review_scores import VERSION

    review = result.get("automatic_review")
    revision = draft["revision"]
    if (
        not isinstance(review, dict)
        or review.get("rubric") != VERSION
        or review.get("mode") not in ("automatic", "score")
        or type(revision) is not int
        or review.get("policy_revision") != revision
        or type(review.get("approved")) is not bool
        or not draft["decision"]
        or json.loads(draft["decision"]) != review
    ):
        return {}, None
    return review, json.dumps([VERSION, revision, review["mode"]])


def _content(db, run, result):
    if (
        not isinstance(result.get("content_id"), str)
        or type(result.get("ready")) is not bool
        or result.get("writing_state") not in ("generated", "reused", "resumed_outline", "local_brief")
    ):
        return None
    draft = db.execute(
        """SELECT json_extract(data,'$.run_id') AS producer,
                       json_extract(data,'$.production_input') AS signature,
                       json_extract(data,'$.review_policy_revision') AS revision,
                       CASE WHEN json_type(data,'$.automatic_review')='object'
                            THEN json_extract(data,'$.automatic_review') END AS decision,
                       json_extract(data,'$.selected_topic.creative_brief.route') AS route,
                       json_type(data,'$.ready') AS checked
                       FROM objects WHERE kind='content' AND id=? AND json_extract(data,'$.day')=?
                       AND json_extract(data,'$.version')=?""",
        (result["content_id"], run["day"], run["version"]),
    ).fetchone()
    reused = result["writing_state"] == "reused"
    if not draft or (not reused and draft["producer"] != run["id"]):
        return None
    if result["writing_state"] == "local_brief" and draft["route"] != "light":
        return None
    if draft["checked"] != ("true" if result["ready"] else "false"):
        return None
    review, basis = _review(draft, result)
    return dict(
        generated=int(not reused),
        reused=int(reused),
        ready=int(result["ready"]),
        reviewed=int(bool(review)),
        approved=int(review.get("approved", False)),
        signature=draft["signature"],
        basis=basis,
        text_score=_score(review, "text"),
        visual_score=_score(review, "visual"),
    )


def capture(db, run, result):
    stage = run["stage"]
    if stage not in FIELDS:
        return
    if stage == "topics":
        result = _topics(db, run)
    elif stage == "content" and isinstance(result, dict):
        result = _content(db, run, result)
    if not isinstance(result, dict):
        return
    counts = {k: result.get(k) for k in FIELDS[stage]}
    if any(type(value) is not int or value < 0 for value in counts.values()):
        return
    if stage == "topics" and "writable" in result:
        counts.update({k: result[k] for k in TOPIC_COUNTS})
    if stage == "organize":
        for key in ("reused_segments", "reused_batches"):
            if type(result.get(key)) is int and result[key] >= 0:
                counts[key] = result[key]
    signature = result.get("signature") if stage in ("topics", "content") else None
    if not isinstance(signature, str) or not re.fullmatch("[a-f0-9]{64}", signature):
        signature = None
    review = result if stage == "content" else {}
    db.execute(
        "INSERT INTO run_outputs VALUES (?,?,?,?,?,?)",
        (
            run["id"],
            json.dumps(counts),
            signature,
            review.get("basis"),
            review.get("text_score"),
            review.get("visual_score"),
        ),
    )


class Outputs:
    def __init__(self, db, stage, rows):
        self.stage = stage
        self.expected = 0
        self.counts = Counter()
        self.signatures = []
        self.revisions = set()
        self.scores = {}
        self.size = 0
        self.classified = 0
        if stage not in FIELDS:
            return
        ids = [row["id"] for row in rows if row["state"] in ("completed", "needs_attention")]
        self.expected = len(ids)
        evidence = db.execute(
            "SELECT * FROM run_outputs WHERE run_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)
        ).fetchall()
        self.size = len(evidence)
        for entry in evidence:
            counts = json.loads(entry["counts"])
            self.classified += int("writable" in counts)
            self.counts.update(counts)
            if entry["input_signature"]:
                self.signatures.append(entry["input_signature"])
            self.revisions.add(entry["review_basis"])
        if self.classified and self.classified != self.size:
            for key in TOPIC_COUNTS:
                self.counts.pop(key, None)
        if self.size and self.size == self.expected and stage == "content":
            for kind in ("text", "visual"):
                values = [entry[kind + "_score"] for entry in evidence]
                if None not in values:
                    self.scores[kind] = sum(Decimal(str(value)) for value in values) / self.size

    def view(self):
        from .task_consumption import number

        if not self.size:
            return None
        return {
            "observations": self.size,
            "expected": self.expected,
            "counts": dict(self.counts),
            "scores": {k: number(round(v, 2)) for k, v in self.scores.items()},
        }


def inputs(previous, current):
    if any(not s.size or s.size != s.expected or len(s.signatures) != s.size for s in (previous, current)):
        return "unknown"
    return "same" if sorted(previous.signatures) == sorted(current.signatures) else "changed"


def _content_checks(previous, current):
    if previous.revisions != current.revisions or len(current.revisions) != 1:
        yield "review_changed"
    if any(s.counts["ready"] != s.size for s in (previous, current)):
        yield "not_ready"
    if any(len(s.scores) < 2 for s in (previous, current)):
        yield "scores_missing"
    if current.counts["approved"] * previous.size < previous.counts["approved"] * current.size or any(
        current.scores[key] < previous.scores[key] for key in current.scores.keys() & previous.scores.keys()
    ):
        yield "quality_lower"


def _comparable(previous, current):
    samples = (previous, current)
    if any(not s.size or s.size != s.expected for s in samples):
        return False
    # Historical receipts did not distinguish a writable card from a held one.
    return not any(s.classified for s in samples) or all(s.classified == s.size for s in samples)


def flags(previous, current):
    stage = current.stage
    if stage not in FIELDS:
        return
    if not _comparable(previous, current):
        yield "output_unknown"
        return

    def difference(key):
        return current.counts[key] * previous.size - previous.counts[key] * current.size

    if stage in ("topics", "content"):
        relation = inputs(previous, current)
        if relation != "same":
            yield "inputs_changed" if relation == "changed" else "inputs_unknown"
    if stage == "content":
        yield from _content_checks(previous, current)
    volume = {"research": "attempted", "organize": "total", "topics": "sources"}.get(stage)
    if volume and difference(volume):
        yield "volume_changed"
    if difference("duplicate_content" if stage == "research" else "reused") or difference("reused_segments"):
        yield "reuse_changed"
    if any(
        difference(k) < 0
        for k in ("new", "succeeded", "added", "organized", "usable", "candidates", "generated", "writable")
    ) or any(difference(k) > 0 for k in ("failed", "pending", "format_incomplete")):
        yield "output_lower"

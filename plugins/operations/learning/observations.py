"""Repair only verifiable historical references, never infer a measure from a title."""

import json

from ..metric_basis import basis
from ..trial_attribution import ELIGIBLE

FIELDS = (
    "id",
    "content_id",
    "value",
    "source",
    "name",
    "definition",
    "platform",
    "account_id",
    "day",
    "unit",
    "observed_at",
    "surface",
    "window_hours",
)


def repair(db, entry):
    evidence = []
    for ref in entry["evidence"]:
        if (
            not isinstance(ref, dict)
            or not ref.get("content_id")
            or not isinstance(ref.get("id"), str)
        ):
            return None
        record = db.execute(
            "SELECT data FROM objects WHERE kind='metric' AND id=? AND " + ELIGIBLE, (ref["id"],)
        ).fetchone()
        if not record:
            return None
        metric = json.loads(record[0])
        if (
            not basis(metric)
            or metric.get("debug_id")
            or metric.get("visibility", "public") != "public"
            or metric.get("platform", "") != entry.get("platform", "")
            or metric.get("value") != ref.get("value")
            or metric.get("content_id") != ref["content_id"]
            or not metric.get("definition")
        ):
            return None
        evidence.append(
            {**ref, **{k: metric[k] for k in FIELDS if k in metric and k != "id"}}
        )
    if (
        len(
            {
                tuple(
                    str(r.get(k, ""))
                    for k in ("name", "definition", "unit", "account_id", "window_hours")
                )
                for r in evidence
            }
        )
        != 1
    ):
        return None
    return evidence


def backfill(store):
    if not store.workspace or getattr(store, "debug_id", None):
        return
    from ..business_run import active
    from ..operator_memory import save

    scope = store.scope
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        rows = db.execute(
            """SELECT data FROM directory.resources
            WHERE business_id=? AND kind='experience' AND json_extract(data,'$.topic_id')=?
            AND json_extract(data,'$.category')='内容实验'
            AND json_extract(data,'$.status') IN ('observing','adopted')
            AND json_extract(data,'$.evidence[0].content_id') IS NOT NULL
            AND json_extract(data,'$.evidence[0].definition') IS NULL
            AND json_extract(data,'$.unverified_metric') IS NULL ORDER BY created LIMIT 50""",
            (scope["business_id"], scope["id"]),
        ).fetchall()
        for (raw,) in rows:
            entry = json.loads(raw)
            evidence = repair(db, entry)
            if evidence:
                entry["evidence"] = evidence
            else:
                entry["unverified_metric"] = True
            entry["revision"] += 1
            save(db, scope["business_id"], "experience", entry)

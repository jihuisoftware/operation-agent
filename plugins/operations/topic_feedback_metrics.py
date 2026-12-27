"""Local-only readings shown alongside explicit feedback, never model evidence."""
from collections import defaultdict
import json
import re

from .metric_basis import Readings, basis, numeric, publication_key
from .policy import local_day, stored_policy
from .trial_attribution import ELIGIBLE


def _project(key, sample):
    return {
        "day": sample.row["day"], "name": key.name, "unit": key.unit,
        "definition": key.definition, "window_hours": key.window_hours,
        "conflict": sample.conflict,
        "value": sample.row["value"] if not sample.conflict and numeric(sample.row.get("value")) else None,
        **(sample.label() or {}),
    }


def matches_post(article, metric):
    if metric["day"] < article["day"]:
        return False
    post = metric.get("publication_key")
    if not post:
        return True
    note = article["note_id"]
    return bool(isinstance(note, str) and re.fullmatch("[a-fA-F0-9]{24}", note) and publication_key(note) == post)


def readings(db, rows, *, limit=3):
    if not rows:
        return {}
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    articles = {row["article"]: row for row in rows}
    groups = defaultdict(lambda: defaultdict(Readings))
    # Read all eligible observations for these manuscripts before limiting the
    # display. A tie or a later missing value may invalidate an earlier number.
    for raw, in db.execute(f"""SELECT data FROM objects WHERE kind='metric'
            AND json_extract(data,'$.account_id')=? AND json_extract(data,'$.platform')='xiaohongshu'
            AND json_extract(data,'$.content_id') IN (SELECT value FROM json_each(?))
            AND json_extract(data,'$.day')<=? AND {ELIGIBLE}
            ORDER BY created DESC,rowid DESC""",
            (rows[0]["account"], json.dumps(list(articles)), local_day(policy))):
        metric = json.loads(raw)
        key = basis(metric)
        if not key:
            continue
        article = articles[metric["content_id"]]
        if matches_post(article, metric):
            groups[article["key"]][key].add(metric)

    result = {}
    for ref, measures in groups.items():
        values = [_project(key, sample) for key, group in measures.items() for sample in group.subjects()]
        result[ref] = sorted(values, key=lambda v: v["day"], reverse=True)[:limit]
    return result

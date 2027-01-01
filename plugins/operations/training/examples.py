"""Assemble bounded manual examples once, without exposing local identities to the writer."""
import json

from .. import writing_samples, writing_style
from . import creative, library, materials, memory


def _works(current, rows):
    for key, mark in writing_style.ratings(current, rows).items():
        if mark["rating"] != "reference":
            continue
        row = rows[key]
        fields = ("scene", "length") if row["structure_only"] else ("title", "body", "scene")
        yield row["body_key"], {field: row[field] for field in fields}


def _workbook(db, current):
    row = db.execute("SELECT data FROM objects WHERE kind='writing_training' AND id=? "
                     "AND json_extract(data,'$.has_references')=1", (memory.key(current["key"]),)).fetchone()
    return creative.unpack(json.loads(row[0])) if row else {"sessions": []}


def _training(db, current, policy, platform, workbook):
    for item in sorted(workbook["sessions"], key=lambda s: s["updated"], reverse=True):
        versions = [v for v in reversed(item["versions"]) if v.get("reference")]
        if not versions:
            continue
        try:
            materials.validate(db, policy, current, platform, item)
        except ValueError:
            continue
        for version in versions:
            # An exercise derived from an existing work grants no extra access to its text.
            if item.get("article"):
                sample = {"scene": item["scene"], "length": len(version["body"])}
            else:
                sample = {"scene": item["scene"], "title": version["title"], "body": version["body"][:220]}
            yield writing_samples.body_key(version["body"]), sample


def collect(db, current, policy, platform, *, rows=None, workbook=None):
    if rows is None:
        rows = writing_samples.usable(writing_style.article_rows(db, current, policy, platform))
    works = _works(current, rows)
    files = library.samples(db, current)
    sessions = _training(db, current, policy, platform, workbook if workbook is not None else _workbook(db, current))
    # Keep each surface's priority. Example-driven writing needs actual text,
    # even when both earlier choices are restricted to structure.
    pools = (files, sessions, works) if workbook is not None else (works, files, sessions)
    seen, counts, result = set(), {}, []
    for pool in pools:
        for key, sample in pool:
            scene = sample["scene"]
            bucket = (scene, "body" in sample)
            if (scene, key) in seen or counts.get(bucket, 0) >= 2:
                continue
            seen.add((scene, key))
            counts[bucket] = counts.get(bucket, 0) + 1
            result.append(sample)
    return result

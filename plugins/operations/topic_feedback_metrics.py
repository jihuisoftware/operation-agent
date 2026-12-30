"""Local-only readings shown alongside explicit feedback, never model evidence."""
from collections import defaultdict
import json
import re

from .metric_basis import Readings, basis, numeric, publication_key
from .policy import local_day, stored_policy
from .trial_attribution import ELIGIBLE


def project_reading(key, sample):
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
    if metric.get("action_id") and metric["action_id"] != article["origin"]["action_id"]:
        return False
    post = metric.get("publication_key")
    if not post:
        return True
    note = article["note_id"]
    return bool(isinstance(note, str) and re.fullmatch("[a-fA-F0-9]{24}", note) and publication_key(note) == post)


def observations(db, articles, through, *, only=None):
    for _, _, post, key, metric in observation_rows(db, articles, through, only=only):
        yield post, key, metric


def observation_rows(db, articles, through, *, only=None):
    # Restrict by manuscript before reading historical observations. One
    # range query also covers sparse imports months after the publication.
    start = min(row["day"] for row in articles.values())
    account = next(iter(articles.values()))["account"]
    where = "AND json_extract(data,'$.name')=?" if only else ""
    args = (start, through, account, json.dumps(list(articles)))
    if only:
        args += (only.name,)
    # The generic creation-order index avoids a sort but visits every metric
    # in the topic. Sort only the observations for the selected manuscripts.
    for ref, created, raw in db.execute(f"""SELECT id,created,data FROM objects INDEXED BY metric_manuscript_days WHERE kind='metric'
            AND json_extract(data,'$.day') BETWEEN ? AND ?
            AND json_extract(data,'$.account_id')=? AND json_extract(data,'$.platform')='xiaohongshu'
            AND json_extract(data,'$.content_id') IN (SELECT value FROM json_each(?))
            {where} AND {ELIGIBLE} ORDER BY created DESC,rowid DESC""", args):
        metric = json.loads(raw)
        key = basis(metric)
        if not key or (only and only != key):
            continue
        article = articles[metric["content_id"]]
        if matches_post(article, metric):
            yield ref, created, article, key, metric


def readings(db, rows, *, limit=3):
    if not rows:
        return {}
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    articles = {row["article"]: row for row in rows}
    groups = defaultdict(lambda: defaultdict(Readings))
    # Limit only after resolving ties, missing values and later observations.
    for article, key, metric in observations(db, articles, local_day(policy)):
        groups[article["key"]][key].add(metric)

    result = {}
    for ref, measures in groups.items():
        values = [project_reading(key, sample) for key, group in measures.items() for sample in group.subjects()]
        result[ref] = sorted(values, key=lambda v: v["day"], reverse=True)[:limit]
    return result

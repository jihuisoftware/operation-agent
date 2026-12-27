"""Retire advice when an import changes a cited reading. Keep the original comparisons."""

import json

from .metric_basis import basis
from .metric_samples import instant


def _replaces(original, incoming, key):
    if basis(original) != key or original.get("day") != incoming["day"]:
        return False
    post = incoming.get("publication_key")
    if original["content_id"] != incoming["content_id"] and not (post and post == original.get("publication_key")):
        return False
    prior, latest = instant(original.get("observed_at")), instant(incoming.get("observed_at"))
    if prior == latest:
        return original.get("value") != incoming.get("value")
    return bool(latest and (not prior or latest > prior))


def _candidates(db, scope, day):
    rows = db.execute(
        """SELECT kind,data FROM directory.resources
           WHERE business_id=? AND kind IN ('experience','weekly')
             AND json_extract(data,'$.topic_id')=?
             AND ((kind='weekly' AND json_extract(data,'$.day')>=?
                   AND json_extract(data,'$.superseded') IS NULL)
               OR (kind='experience' AND json_extract(data,'$.last_review')>=?
                   AND json_array_length(data,'$.observations')>0))""",
        (scope["business_id"], scope["id"], day, day),
    )
    for kind, raw in rows:
        item = json.loads(raw)
        if kind == "weekly":
            ids = set(item.get("metric_ids", [])) or {
                r["id"] for r in item["evidence"] if (not day or r.get("day") == day) and r.get("id")
            }
        else:
            ids = {key for sample in item["observations"] if not sample.get("superseded")
                   for key in sample.get("metric_ids", [])}
        if ids:
            yield kind, item, ids


def _retire_trial(db, business, item, replaced):
    from .operator_memory import save

    samples = item["observations"]
    for sample in samples:
        if replaced.intersection(sample.get("metric_ids", [])):
            sample["superseded"] = True
    if any(s.get("superseded") for s in samples[-2:]):
        item.update(guidance="observe", outcome="指标已更新，待重新验证")
    item["revision"] += 1
    save(db, business, "experience", item)


def retire_advice(store, db, incoming, identity):
    """Run inside the successful metric insert, including operator-reported trials."""
    if not store.workspace:
        return
    # Older clients leave this receipt pending. A failure here also rolls back
    # the metric, its receipt and any affected advice in the same transaction.
    db.execute("DELETE FROM metric_review_due WHERE metric=?", (identity,))
    key = basis(incoming)
    if not key or not incoming.get("day"):
        return
    from .learning.daily_comparisons import invalidate
    invalidate(store, db, incoming["day"], key, identity)
    rows = list(_candidates(db, store.scope, incoming["day"]))
    if not rows:
        return
    cited = {ref for _, _, ids in rows for ref in ids}
    originals = db.execute(
        "SELECT id,data FROM objects WHERE kind='metric' AND id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(cited)),),
    )
    replaced = {ref for ref, raw in originals if _replaces(json.loads(raw), incoming, key)}
    retire_citations(store, db, replaced, rows)


def cited_readings(store, db):
    """Return the original ledger rows, including references beyond the six shown in a week."""
    ids = {key for _, _, refs in _candidates(db, store.scope, "") for key in refs}
    if ids:
        for key, raw in db.execute(
            "SELECT id,data FROM objects WHERE kind='metric' AND id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(ids)),),
        ):
            yield key, json.loads(raw)


def replacements(originals, samples, key):
    by_content, by_post = {}, {}
    for ref, row in originals:
        by_content.setdefault(row["content_id"], set()).add(ref)
        if post := row.get("publication_key"):
            by_post.setdefault(post, set()).add(ref)
    indexed = dict(originals)
    changed = set()
    for incoming in samples:
        refs = by_content.get(incoming["content_id"], set()) | by_post.get(incoming.get("publication_key"), set())
        changed.update(ref for ref in refs if ref not in changed and _replaces(indexed[ref], incoming, key))
    return changed


def retire_citations(store, db, replaced, rows=None):
    if rows is None:
        rows = list(_candidates(db, store.scope, ""))
    business = store.scope["business_id"]
    for kind, item, ids in rows:
        if not replaced.intersection(ids):
            continue
        if kind == "experience":
            _retire_trial(db, business, item, replaced)
        else:
            # Preserve the issue date and sort order. An older week must not become the latest.
            db.execute("""UPDATE directory.resources SET data=json_set(data,'$.superseded',json('true'))
                          WHERE business_id=? AND kind='weekly' AND id=?""", (business, item["id"]))

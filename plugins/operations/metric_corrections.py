"""Retire advice when an import changes a cited reading. Keep the original comparisons."""

from collections import defaultdict
import json

from . import trial_attribution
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


def platform_references(store, db):
    return {ref for _, _, ids in trial_attribution.findings(db, store.scope, platform_only=True) for ref in ids}


def retire_platform_reviews(store, db, replaced):
    if replaced:
        trial_attribution.retire_findings(
            store, db, replaced, "试运营指标已更新或有冲突，原判断已停用", platform_only=True
        )


def retire_advice(store, db, incoming, identity, *, previous=None):
    """Run inside the successful metric insert, including operator-reported trials."""
    if not store.workspace:
        return
    # Older clients leave this receipt pending. A failure here also rolls back
    # the metric, its receipt and any affected advice in the same transaction.
    db.execute("DELETE FROM metric_review_due WHERE metric=?", (identity,))
    db.execute("DELETE FROM platform_review_due WHERE metric=?", (identity,))
    key = basis(incoming)
    if not key or not incoming.get("day"):
        return
    from .learning.daily_comparisons import invalidate
    invalidate(store, db, incoming["day"], key, identity, previous=previous)
    rows = list(_candidates(db, store.scope, incoming["day"]))
    platform = platform_references(store, db)
    cited = platform | {ref for _, _, ids in rows for ref in ids}
    replaced = {ref for ref, row in cited_readings(db, cited) if _replaces(row, incoming, key)}
    retire_platform_reviews(store, db, replaced & platform)
    if previous is not None:
        replaced.add(previous["id"])
    retire_citations(store, db, replaced, rows)


def review_references(store, db):
    """Include references beyond the six shown in a week."""
    return {key for _, _, refs in _candidates(db, store.scope, "") for key in refs}


def cited_readings(db, ids):
    if ids:
        for key, raw in db.execute(
            "SELECT id,data FROM objects WHERE kind='metric' AND id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(ids)),),
        ):
            yield key, json.loads(raw)


def citation_groups(db, refs, groups=None):
    citations = defaultdict(list)
    for ref, row in cited_readings(db, refs):
        group = (row.get("day"), basis(row))
        if all(group) and (groups is None or group in groups):
            citations[group].append((ref, row))
    return citations


def superseded_platform_refs(db, refs, groups=None):
    """Review inputs can omit a later sample outside the bounded planning window."""
    from .feedback import samples

    replaced = set()
    for (day, key), originals in citation_groups(db, refs, groups).items():
        current = (sample for _, sample in samples(db, day, only=key))
        replaced.update(replacements(originals, current, key))
    return replaced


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
            from .weekly_decisions import archive
            archive(db, business, {**item, "superseded": True})

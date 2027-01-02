"""Catch up on operating data written while an earlier plugin owned the topic."""

from collections import defaultdict
import json

from .. import feedback, metric_corrections, trial_attribution, trial_rollback
from ..metric_basis import Readings, basis
from . import comparison_scopes, daily_comparisons

# The single NULL exists only at installation. Until the first successful
# transaction we must check all referenced groups, even after an interrupted
# schema upgrade. New clients consume their own receipts in the insert transaction.
SCHEMA = """
CREATE TABLE IF NOT EXISTS metric_review_due AS SELECT CAST(NULL AS TEXT) AS metric;
CREATE TRIGGER IF NOT EXISTS metric_review_import AFTER INSERT ON objects WHEN NEW.kind='metric'
BEGIN
    INSERT INTO metric_review_due VALUES(NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS forget_pending_metric AFTER DELETE ON objects WHEN OLD.kind='metric'
BEGIN
    DELETE FROM metric_review_due WHERE metric=OLD.id;
END;
-- Older plugins consume metric_review_due without checking platform findings.
CREATE TABLE IF NOT EXISTS platform_review_due AS SELECT CAST(NULL AS TEXT) AS metric;
CREATE TRIGGER IF NOT EXISTS platform_review_import AFTER INSERT ON objects WHEN NEW.kind='metric'
BEGIN
    INSERT INTO platform_review_due VALUES(NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS forget_platform_metric AFTER DELETE ON objects WHEN OLD.kind='metric'
BEGIN
    DELETE FROM platform_review_due WHERE metric=OLD.id;
END;
"""


def _imports(db, *, platform=False):
    table = "platform_review_due" if platform else "metric_review_due"
    pending = defaultdict(set)
    for ref, raw in db.execute(
        f"""SELECT id,data FROM objects WHERE kind='metric'
           AND id IN (SELECT metric FROM {table}) AND """
        + trial_attribution.ELIGIBLE
    ):
        row = json.loads(raw)
        key = basis(row)
        if key and row.get("day"):
            pending[row["day"], key].add(ref)
    return pending


def _readings(db, group, pending):
    day, key = group
    samples = [row for _, row in feedback.samples(db, day, only=key)]
    before, current = Readings(), Readings()
    for sample in samples:
        current.add(sample)
        if sample["id"] not in pending:
            before.add(sample)
    changed = bool(pending) and daily_comparisons._signature(before) != daily_comparisons._signature(current)
    return current, samples, changed


def _stale_strategy(store, db):
    from ..business_strategy import changes, direction
    from ..policy import local_day, stored_policy

    scope = store.scope
    day = local_day(
        stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    )
    cached = db.execute(
        """SELECT t.value FROM directory.resources r, json_each(r.data,'$.topics') t
           WHERE r.business_id=? AND r.kind='strategy' AND json_extract(r.data,'$.epoch')=?
             AND json_extract(t.value,'$.topic_id')=? AND json_extract(t.value,'$.day')=?
           ORDER BY r.created DESC LIMIT 1""",
        (scope["business_id"], scope["run_epoch"], scope["id"], day),
    ).fetchone()
    if not cached:
        return False
    previous = json.loads(cached[0])
    signals = changes(db, day)
    return previous.get("signals") != signals[:12] or previous.get("direction") != direction(signals)


def _audit_platforms(store, db):
    initial = db.execute("SELECT 1 FROM platform_review_due WHERE metric IS NULL").fetchone()
    pending = {} if initial else _imports(db, platform=True)
    if not initial and not pending:
        return False
    refs = metric_corrections.platform_references(store, db)
    replaced = metric_corrections.superseded_platform_refs(db, refs, None if initial else pending)
    metric_corrections.retire_platform_reviews(store, db, replaced)
    return bool(replaced)


def _audit(store, db, initial, pending):
    observations = defaultdict(list)
    for group, record in daily_comparisons.observations(store, db):
        if initial or group in pending:
            observations[group].append(record)
    refs = metric_corrections.review_references(store, db)
    citations = metric_corrections.citation_groups(db, refs, None if initial else pending)

    changed = initial and _stale_strategy(store, db)
    replaced = set()
    for group in pending.keys() | observations.keys() | citations.keys():
        current, samples, different = _readings(db, group, pending.get(group, ()))
        if different and daily_comparisons._in_strategy_window(db, group[0]):
            changed = True
        if group in observations and daily_comparisons.suspend_changed(
            store, db, observations[group], current
        ):
            changed = True
        if group in citations:
            replaced.update(metric_corrections.replacements(citations[group], samples, group[1]))
    if replaced:
        # Reload the experience here: the same entry can also be a daily
        # comparison suspended above. Never overwrite that decision.
        metric_corrections.retire_citations(store, db, replaced)
    return changed or bool(replaced)


def reconcile(store, db):
    removals = comparison_scopes.pending(db, store.scope)
    if not removals and not db.execute(
        "SELECT 1 FROM metric_review_due UNION ALL SELECT 1 FROM platform_review_due LIMIT 1"
    ).fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if removals:
        comparison_scopes.recover_removals(db, store.scope)
    initial = bool(db.execute("SELECT 1 FROM metric_review_due WHERE metric IS NULL").fetchone())
    pending = _imports(db)
    platforms_changed = _audit_platforms(store, db)
    if ((initial or pending) and _audit(store, db, initial, pending)) or platforms_changed:
        trial_attribution.advance_generation(db, store.scope["business_id"])
        trial_rollback.retire_cache(store, db)
    db.execute("DELETE FROM metric_review_due")
    db.execute("DELETE FROM platform_review_due")

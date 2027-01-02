"""One daily observation per topic and metric basis, independent of import and device IDs."""
import json

from .. import operator_memory
from ..metric_basis import Readings, basis, numeric
from ..store import encoded


def _identity(scope, day, key):
    return operator_memory.identity("daily-comparison", scope["id"], day, key)


def _signature(group):
    subjects = []
    for sample in group.subjects():
        row = sample.row
        key = ("post", row["publication_key"]) if row.get("publication_key") else ("draft", row["content_id"])
        value = row.get("value")
        reading = value.as_integer_ratio() if not sample.conflict and numeric(value) else None
        stamp = sample.stamp.isoformat() if sample.stamp else ""
        subjects.append((key, stamp, reading, sample.conflict))
    return operator_memory.identity(sorted(subjects))


def _legacy_key(item):
    evidence = [{k: r.get(k) for k in ("id", "content_id", "value", "source", "title")} for r in item["evidence"]]
    return operator_memory.identity("内容实验", item["text"], evidence)


def _original_basis(db, item, day):
    from .observations import repair

    evidence = item["evidence"]
    if any(not basis(r) for r in evidence):
        # Early reports omitted the observation window. Recover it only
        # from the original ledger entries, never from the new import.
        evidence = repair(db, item)
    if evidence and all(r.get("day") == day and basis(r) == basis(evidence[0]) for r in evidence):
        return basis(evidence[0])
    return None


def report_items(report):
    for item in report.get("suggestions", []):
        if not isinstance(item, dict) or not item.get("text"):
            continue
        evidence = item.get("evidence")
        if isinstance(evidence, list) and evidence and all(isinstance(r, dict) for r in evidence):
            yield item


def _previous(db, scope, day):
    # Original reports survive edits and deletions. An old tombstone has no
    # statement left and must still suppress re-learning under the new identity.
    previous = set()
    for raw, in db.execute("""SELECT data FROM objects WHERE kind='review'
                            AND json_extract(data,'$.day')=?""", (day,)):
        for item in report_items(json.loads(raw)):
            if not db.execute("""SELECT 1 FROM directory.resources WHERE business_id=? AND kind='experience'
                    AND id=? AND json_extract(data,'$.topic_id')=?""",
                    (scope["business_id"], _legacy_key(item), scope["id"])).fetchone():
                continue
            if key := _original_basis(db, item, day):
                previous.add(key)
    return previous


def _facts(day, key, group):
    return {"day": day, **key._asdict(), "sample_size": len(group.valid), "missing": group.missing,
            "conflicts": group.conflicts, "signature": _signature(group)}


def remember(store, db, day, suggestions, groups, complete):
    scope = store.scope
    previous = _previous(db, scope, day)
    for item in suggestions:
        key = basis(item["evidence"][0])
        if key in previous:
            continue
        facts = _facts(day, key, groups[key])
        if complete is not groups and facts["signature"] != _signature(complete[key]):
            continue
        identity = _identity(scope, day, key)
        row = operator_memory.observation(store, "内容实验", item["text"], item["evidence"], key.platform, (), identity)
        row["daily_comparison"] = facts
        db.execute("INSERT OR IGNORE INTO directory.resources VALUES (?,?,?,?,?)",
                   (scope["business_id"], "experience", identity, encoded(row), row["created"]))


def observations(store, db, day=None):
    from .observations import repair

    scope = store.scope
    for raw, in db.execute("""SELECT data FROM directory.resources WHERE business_id=? AND kind='experience'
            AND json_extract(data,'$.topic_id')=? AND json_extract(data,'$.category')='内容实验'
            AND json_extract(data,'$.status') IN ('observing','adopted')
            AND coalesce(json_extract(data,'$.unverified_metric'),0)=0
            AND json_extract(data,'$.evidence[0].content_id') IS NOT NULL
            AND (? IS NULL OR coalesce(json_extract(data,'$.evidence[0].day'),?)=?)""",
            (scope["business_id"], scope["id"], day, day, day)):
        row = json.loads(raw)
        evidence = row["evidence"]
        if not basis(evidence[0]):
            evidence = repair(db, row)
            if not evidence:
                continue
            row["evidence"] = evidence
        first = evidence[0]
        if first.get("day") and (day is None or first["day"] == day):
            yield (first["day"], basis(first)), row


def _in_strategy_window(db, day):
    from ..business_strategy import windows
    from ..policy import local_day, stored_policy

    raw, = db.execute("SELECT data FROM settings WHERE id=1").fetchone()
    start, _, today = windows(local_day(stored_policy(json.loads(raw))))
    return start <= day <= today


def invalidate(store, db, day, key, identity, *, previous=None):
    from ..feedback import samples
    from ..trial_attribution import advance_generation

    records = [row for group, row in observations(store, db, day) if group == (day, key)]
    if not records and not _in_strategy_window(db, day):
        return
    before, group = Readings(), Readings()
    if previous is not None:
        # Explicit corrections archive the old row before recalculating the group.
        before.add(previous)
    for _, sample in samples(db, day, only=key):
        group.add(sample)
        if sample["id"] != identity:
            before.add(sample)
    signature = _signature(group)
    if signature == _signature(before):
        return
    # Fence a coordinator that read the old snapshot, even if the lesson
    # was already suspended by an earlier correction.
    advance_generation(db, store.scope["business_id"])
    suspend_changed(store, db, records, group)


def suspend_changed(store, db, records, group):
    changed = False
    signature = _signature(group)
    for row in records:
        original = row.get("daily_comparison")
        if original:
            if original["signature"] == signature:
                continue
        elif not _legacy_changed(db, group, row):
            continue
        row.update(unverified_metric=True, guidance="observe", revision=row["revision"]+1,
                   metric_change="同一采样时刻的读数冲突" if group.conflicts else "原观察日的可比读数已更新")
        operator_memory.save(db, store.scope["business_id"], "experience", row)
        changed = True
    return changed


def _legacy_changed(db, group, row):
    ids = [e.get("id") for e in row["evidence"] if isinstance(e, dict)]
    old = Readings()
    for raw, in db.execute("SELECT data FROM objects WHERE kind='metric' AND id IN (SELECT value FROM json_each(?))",
                           (json.dumps(ids),)):
        source = json.loads(raw)
        if basis(source):
            old.add(source)
    return _signature(old) != _signature(group)


STALE = "经验或可比指标已变化，请刷新后重新核对"


def _recompute(store, db, row):
    from ..business_run import active
    from ..feedback import comparisons, readings
    from ..policy import local_day, stored_policy

    scope = store.scope
    if (not active(store, db) or row.get("topic_id") != scope["id"] or not row.get("metric_change")
            or row.get("status") not in ("observing", "adopted") or not row.get("unverified_metric")
            or row.get("category") != "内容实验" or not row.get("evidence")):
        raise ValueError(STALE)
    first = row["evidence"][0]
    key, day = basis(first), first.get("day")
    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    today = local_day(stored_policy(json.loads(raw)))
    if not key or not day or day > today:
        raise ValueError(STALE)
    if row.get("trial_day") == today:
        raise ValueError("今天的试验仍有关联，请先撤回或在试验结束后核对")
    group = readings(db, day, only=key)[key]
    facts = _facts(day, key, group)
    proposal = comparisons(db, {key: group})
    token = operator_memory.identity(str(store.workspace.root), scope["business_id"], scope["id"],
                                     scope["run_epoch"], version, row["id"], row["revision"], facts, proposal)
    return facts, proposal[0] if proposal else None, token


def preview(store, identity, revision):
    owner = operator_memory.experience_owner(store, identity)
    with owner.connection() as db:
        db.execute("BEGIN")
        saved = db.execute("""SELECT data FROM directory.resources
             WHERE business_id=? AND kind='experience' AND id=?""",
             (owner.scope["business_id"], identity)).fetchone()
        row = json.loads(saved[0]) if saved else {}
        if row.get("revision") != revision:
            raise ValueError(STALE)
        facts, item, token = _recompute(owner, db, row)
    facts.pop("signature")
    if not item:
        return facts
    fields = ("title", "content_id", "value", "observed_at", "source")
    return {**facts, "text": item["text"], "comparison": token,
            "evidence": [{k: sample.get(k) for k in fields} for sample in item["evidence"][:6]]}


def refresh(store, db, row, body):
    if (set(body) != {"epoch", "revision", "action", "comparison"}
            or type(body["epoch"]) is not int or type(body["revision"]) is not int):
        raise ValueError(STALE)
    facts, item, token = _recompute(store, db, row)
    if not item or body["comparison"] != token:
        raise ValueError(STALE)
    # save() archives the exact prior decision. Never transfer a previous
    # adoption, authorization or trial into a corrected observation.
    fresh = operator_memory.observation(store, "内容实验", item["text"], item["evidence"],
                                        facts["platform"], (), row["id"])
    fresh.update(daily_comparison=facts, revision=row["revision"])
    for field in ("valid_until", "topic_only"):
        if field in row:
            fresh[field] = row[field]
    return fresh

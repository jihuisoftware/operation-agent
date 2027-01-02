"""Local version checks for ordinary trial manuscripts, independent of publication receipts."""
import json

from . import platform_evidence, trial_periods
from .learning import account_scope
from .learning.evidence import provenance
from .operator_memory import identity
from .policy import local_day, now_iso, stored_policy


def capture(candidate, versions, inputs, history, task):
    # Only count material actually supplied, not every source on the platform card.
    keys = {item["source_id"] for item in inputs["findings"]}
    if candidate.get("source_id") and (inputs["evidence"] or inputs.get("audience")):
        keys.add(candidate["source_id"])
    if inputs["unknowns"]:
        keys.update(candidate.get("question_editions", {}))
    trials = {trial["id"]: revision for revision, trial in history}
    memories = {r["id"]: r["revision"] for r in inputs["business_experience"] if r["id"] not in trials}
    return {"sources": {key: versions[key].stamp for key in keys}, "experience": memories,
            "trials": trials, "task": task if memories else None}


def _binding(scope, key, draft, refs):
    return identity("trial-basis-v1", scope["business_id"], scope["id"], scope["account"], key, draft, refs)


def bound(scope, key, draft, data):
    refs = data.get("references")
    if refs and _binding(scope, key, draft, refs) == data.get("binding"):
        return refs


def record(store, db, key, draft, refs):
    from .store import encoded

    data = {"references": refs, "binding": _binding(store.scope, key, draft, refs)}
    db.execute("INSERT INTO objects VALUES (?,'trial_basis',?,?)",
               ("trial-basis:" + key, encoded(data), now_iso()))


def _available(row, revision, day):
    return bool(row and row.get("revision") == revision and not row.get("unverified_metric")
                and row.get("status") in ("observing", "adopted")
                and (not row.get("valid_until") or row["valid_until"] >= day))


def _memory(row, day, draft, topic, task):
    if row.get("question") or row.get("platform") not in ("", draft["platform"]):
        return False
    if row.get("topic_only") and row["topic_id"] != topic:
        return False
    if not account_scope.matches(row, draft["account"]):
        return False
    if row["status"] != "adopted" and not (task and row.get("trial_task_id") == task
            and row.get("trial_day") == day and row["topic_id"] == topic):
        return False
    return not provenance(row, day)["stale"]


def _trial(row, day, draft, topic):
    return (row["topic_id"] == topic and row.get("last_review", day) < day and trial_periods.verified(row)
            and all(item.get("account_id") == draft["account"] and item.get("platform") == draft["platform"]
                    for item in row["observations"][-2:]))


class Reader:
    """Share reads only within the current topic's read transaction."""

    def __init__(self, store, db):
        self.store, self.db = store, db
        self.policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
        self.day = local_day(self.policy)
        self.sources = {}
        self.memories = {}

    def _source(self, key, stamp):
        if key not in self.sources:
            version = platform_evidence.edition(self.db, self.policy, self.day, key)
            self.sources[key] = version.stamp if version else None
        return self.sources[key] == stamp

    def _resource(self, key):
        if key not in self.memories:
            row = self.db.execute("""SELECT data FROM directory.resources
                                   WHERE business_id=? AND kind='experience' AND id=?""",
                                  (self.store.scope["business_id"], key)).fetchone()
            self.memories[key] = json.loads(row[0]) if row else None
        return self.memories[key]

    def _current(self, group, key, version, draft, task):
        if group == "sources":
            return self._source(key, version)
        row = self._resource(key)
        if not _available(row, version, self.day):
            return False
        topic = self.store.scope["id"]
        if group == "trials":
            return _trial(row, self.day, draft, topic)
        return _memory(row, self.day, draft, topic, task)

    def describe(self, key, draft, raw):
        if not raw:
            return {"state": "unrecorded"}
        refs = bound(self.store.scope, key, draft, json.loads(raw))
        if not refs:
            return {"state": "mismatch"}
        result = {}
        for group in ("sources", "experience", "trials"):
            items = refs[group]
            changed = sum(not self._current(group, name, version, draft, refs["task"])
                          for name, version in items.items())
            result[group] = {"total": len(items), "changed": changed}
        if not any(counts["total"] for counts in result.values()):
            return {"state": "empty"}
        return {"state": "changed" if any(c["changed"] for c in result.values()) else "unchanged", **result}

"""Pin the operator choices used by one decision without changing the model's context."""

from dataclasses import dataclass, replace
import json

from .. import operating_goals, operator_experiments
from ..outcomes import StageSkipped


def _weekly(db, business, topic, day):
    row = db.execute(
        """SELECT json_remove(data,'$.metric_ids') FROM directory.resources
           WHERE business_id=? AND kind='weekly' AND json_extract(data,'$.topic_id')=?
             AND json_extract(data,'$.day')<=? ORDER BY created DESC LIMIT 1""",
        (business, topic, day),
    ).fetchone()
    current = json.loads(row[0]) if row else None
    # A withdrawn week must not expose an earlier recommendation.
    if current and not current.get("superseded"):
        return current


@dataclass(frozen=True)
class Guidance:
    business: str
    topic: str
    goal_revision: int
    weekly: dict | None
    references: frozenset[tuple[str, str, int]]

    def include(self, data, due):
        # A single experience can be a trial, a recalled preference and up for
        # review. Keep both revisions if an edit landed between the reads.
        refs = {("experience", r["id"], r["revision"]) for r in data.get("business_experience", [])}
        visible = {r["id"] for r in data.get("review_due", [])}
        for row in due:
            if row["id"] in visible:
                kind = "candidate" if "trial_task" in row else "experience"
                refs.add((kind, row["id"], row["revision"]))
        return replace(self, references=self.references.union(refs))

    def check(self, db, day):
        if operating_goals.read(db, self.business)["revision"] != self.goal_revision:
            raise StageSkipped("经营目标或品牌偏好已更新，保留原计划")
        if _weekly(db, self.business, self.topic, day) != self.weekly:
            raise StageSkipped("本周经营判断已变化，保留原计划")
        for kind, key, revision in self.references:
            if not db.execute(
                """SELECT 1 FROM directory.resources WHERE business_id=? AND kind=? AND id=?
                     AND json_extract(data,'$.revision')=?
                     AND json_extract(data,'$.status') NOT IN ('expired','removed')
                     AND coalesce(json_extract(data,'$.unverified_metric'),0)=0""",
                (self.business, kind, key, revision),
            ).fetchone():
                raise StageSkipped("经营经验或复盘依据已变化，保留原计划")


def capture(store, day):
    scope = store.scope
    business, topic = scope["business_id"], scope["id"]
    with store.connection() as db:
        db.execute("BEGIN")
        trials = operator_experiments.verified_trials(db, scope, day)
        weekly = _weekly(db, business, topic, day)
        revision = operating_goals.read(db, business)["revision"]
    refs = frozenset(("experience", r["id"], r["revision"]) for r in trials)
    return Guidance(business, topic, revision, weekly, refs), operator_experiments.trial_inputs(trials)

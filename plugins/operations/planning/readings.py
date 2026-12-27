"""Use the same bounded, public metric projection before and after model generation."""

from dataclasses import dataclass
import json

from ..metric_samples import projected
from ..outcomes import StageSkipped
from ..trial_attribution import ELIGIBLE
from .evidence import Sources
from .guidance import Guidance


def readings(db, day):
    fields = ("content_id", "account_id", "publication_key", "window_hours",
              "name", "definition", "unit", "value", "day", "platform")
    result = []
    for key, raw in db.execute(
        f"""SELECT id,data FROM objects WHERE kind='metric' AND {ELIGIBLE}
           AND coalesce(json_extract(data,'$.debug_id'),'') IN ('',0)
           AND (json_type(data,'$.visibility') IS NULL OR json_extract(data,'$.visibility')='public')
           AND json_extract(data,'$.day')<=?
           ORDER BY created DESC, rowid DESC LIMIT 100""",
        (day,),
    ):
        row = json.loads(raw)
        result.append({"id": key, **{k: row.get(k) for k in fields}, **projected(row)})
    return result


def check_inputs(db, day, metrics, sources, guidance):
    if guidance:
        guidance.check(db, day)
    if readings(db, day) != metrics:
        raise StageSkipped("经营指标已更新，保留原计划，本轮建议未采用")
    if sources:
        sources.check(db)


@dataclass(frozen=True)
class Decision:
    metrics: list
    due: list | None
    response: dict
    sources: Sources | None = None
    guidance: Guidance | None = None

    def check(self, db, day):
        check_inputs(db, day, self.metrics, self.sources, self.guidance)

    def save_reviews(self, store, db, day):
        from ..operator_experiments import weekly
        from .reviews import retrospective

        if self.due is not None:
            retrospective(store, db, day, self.due, self.metrics, self.response.get("reviews", []))
            weekly(store, db, day, self.metrics, self.response.get("weekly"))

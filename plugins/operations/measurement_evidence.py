"""Explain a verified post's selected sample without exposing imported labels, IDs or payloads."""
from dataclasses import dataclass
import re
from zoneinfo import ZoneInfo

from . import publication_measurements as single, weekly_measurements as weekly
from .metric_basis import numeric
from .metric_samples import Sample, instant
from .operator_memory import identity
from .policy import local_day
from .topic_feedback_metrics import observation_rows, readings
from .writing_drafts import DraftConflict

SIZE = 10
STALE = "原作、账号或采样明细已变化，请刷新后重新核对"
LATER = "请填写晚于当前读数的实际采样日期或时刻，原记录会保留"


@dataclass(frozen=True)
class Observation:
    ref: str
    created: str
    sample: Sample
    early: bool

    def order(self):
        return self.sample.row["day"], self.sample.stamp is not None, self.sample.stamp


def _series(db, post, metric, today, zone, *, review):
    key = weekly.criterion(post["account"], metric)
    bounds = single.observation_start(db, post["origin"]["action_id"], post, zone)
    timezone = ZoneInfo(zone)
    samples, selected = [], None
    by_time = {}
    for ref, created, _, _, row in observation_rows(db, {post["article"]: post}, today, only=key):
        sample = Sample(row, instant(row.get("observed_at")))
        early = weekly.before_release(row["day"], sample.stamp, bounds, timezone)
        samples.append(Observation(ref, created, sample, early))
        if review and early:
            continue
        selected = selected.combine(sample) if selected else sample
        if sample.stamp:
            group = (row["day"], sample.stamp)
            other = by_time.get(group)
            by_time[group] = other.combine(sample) if other else sample

    # Preserve database insertion order for day-only ties, just like Sample.combine.
    samples.sort(key=Observation.order, reverse=True)
    conflicts = {group for group, item in by_time.items() if item.conflict}
    snapshot = identity("measurement-series", post["key"], key, today, zone, bounds, review,
                        [(obs.ref, obs.created, obs.sample.row) for obs in samples])
    return selected, samples, conflicts, snapshot


def _source(ref, row):
    if row.get("id") and ref == "metric:" + str(row["id"]):
        return "import"
    if row.get("origin") == "operator" and row.get("action_id") and ref == single.record_key(row):
        return "registration"
    return "other"


def _attribution(row):
    if row.get("action_id"):
        return "both" if row.get("publication_key") else "action"
    return "publication" if row.get("publication_key") else "manuscript"


def _item(observation, winner, conflicts, review):
    row, stamp = observation.sample.row, observation.sample.stamp
    recorded = instant(observation.created)
    same = bool(winner and (row is winner.row or (
        stamp and winner.stamp == stamp and winner.row["day"] == row["day"])))
    excluded = review and observation.early
    return dict(
        day=row["day"], observed_at=stamp.isoformat() if stamp else None,
        recorded_at=recorded.isoformat() if recorded else None,
        value=row["value"] if numeric(row.get("value")) else None,
        current=same and not excluded, early=observation.early,
        conflict=not excluded and (row["day"], stamp) in conflicts,
        source=_source(observation.ref, row), attribution=_attribution(row),
        surface=row.get("surface") if row.get("surface") in ("web", "app") else None,
    )


def _summary(sample):
    if not sample:
        return {"state": "missing"}
    result = {"day": sample.row["day"], "observed_at": sample.stamp.isoformat() if sample.stamp else None}
    if sample.conflict:
        return dict(result, state="conflict")
    if not numeric(sample.row.get("value")):
        return dict(result, state="unknown")
    return dict(result, state="recorded", value=sample.row["value"])


def _page(db, post, metric, today, zone, body, *, review):
    winner, samples, conflicts, snapshot = _series(db, post, metric, today, zone, review=review)
    if "snapshot" in body and body["snapshot"] != snapshot:
        raise DraftConflict(STALE)
    pages = max(1, (len(samples) + SIZE - 1) // SIZE)
    page = body["page"]
    if page > pages:
        raise DraftConflict(STALE)
    section = samples[(page - 1) * SIZE:page * SIZE]
    return dict(snapshot=snapshot, page=page, pages=pages, total=len(samples), timezone=zone,
                current=_summary(winner), items=[_item(item, winner, conflicts, review) for item in section])


def _validate(body, extra):
    fields = {"key", "page"} | extra
    if "snapshot" in body:
        fields.add("snapshot")
    if (set(body) != fields or type(body["page"]) is not int or body["page"] < 1
            or (body["page"] != 1 and "snapshot" not in body)
            or any(not isinstance(body[field], str) or not body[field] for field in fields - {"page"})):
        raise ValueError("请核对指标、作品和页码")


def week(store, body):
    from .measurement_batch import context

    _validate(body, {"target_topic", "week_start", "action_id"})
    if not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", body["week_start"]):
        raise ValueError("请核对发布周")
    with store.connection() as db:
        db.execute("BEGIN")
        posts, policy, metric = context(store, db, body, history=True)
        post = posts.get(body["action_id"])
        if not post:
            raise DraftConflict(STALE)
        return _page(db, post, metric, local_day(policy), policy["timezone"], body, review=True)


def publication(store, action, body):
    _validate(body, {"criterion"})
    with store.connection() as db:
        db.execute("BEGIN")
        post, view = single.target(store, db, action)
        if body["key"] != view["key"]:
            raise DraftConflict(STALE)
        for item in readings(db, [post], limit=12).get(post["key"], []):
            if single.reading_key(view["key"], item) == body["criterion"]:
                return _page(db, post, item, view["today"], view["timezone"], body, review=False)
        raise DraftConflict(STALE)


def require_newer(db, post, incoming, expected, today, zone, *, review):
    latest, _, _, snapshot = _series(db, post, incoming, today, zone, review=review)
    if snapshot != expected or _summary(latest)["state"] not in ("unknown", "conflict"):
        raise DraftConflict(STALE)
    stamp = instant(incoming.get("observed_at"))
    if incoming["day"] < latest.row["day"] or (incoming["day"] == latest.row["day"] and (
            not stamp or latest.stamp and stamp <= latest.stamp)):
        raise DraftConflict(LATER)

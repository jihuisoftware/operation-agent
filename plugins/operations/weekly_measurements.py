"""Separate a publication week from the observation days that can follow it."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from . import operating_goals, publication_subject
from .metric_basis import Basis, numeric
from .metric_samples import Sample, instant
from .topic_feedback_metrics import observations


def monday(day):
    today = date.fromisoformat(day)
    return today - timedelta(days=today.weekday())


def criterion(account, metric):
    if account and metric:
        return Basis("xiaohongshu", account, metric["name"], metric["definition"], metric["unit"], metric["window_hours"])


def focus(objectives, account, day):
    key = criterion(account, objectives.get("review_metric"))
    if key:
        return key, monday(day).isoformat()


def preset(store, db, post, today):
    goal = operating_goals.read(db, store.scope["business_id"])
    if monday(today).isoformat() <= post["day"] <= today:
        return operating_goals.effective(goal, today).get("review_metric")


def closed_week(db, business, today, selected=None, *, cache=None):
    current = monday(today)
    start = monday(selected) if selected else current - timedelta(days=7)
    if start >= current:
        return None
    if cache is not None and start in cache:
        return cache[start]
    goal = operating_goals.historical_review(db, business, start.isoformat(), (start + timedelta(days=6)).isoformat())
    if cache is not None:
        cache[start] = goal
    return goal


def eligible_posts(posts):
    # An external post can be associated with multiple local drafts. Count it
    # once, and only use readings attributed to the matching original draft.
    seen = set()
    result = {}
    for post in posts:
        note = post["note_id"]
        if note:
            if not isinstance(note, str) or note in seen:
                continue
            seen.add(note)
        result[post["article"]] = post
    return result


def before_release(day, stamp, bounds, timezone):
    earliest, clock = bounds
    if day < earliest:
        return True
    if not stamp or not clock:
        return False
    return stamp.astimezone(timezone).strftime("%Y-%m-%d %H:%M") < earliest + " " + clock


def _observations(db, articles, today, metric, zone):
    from .publication_measurements import observation_start

    account = next(iter(articles.values()))["account"]
    key = criterion(account, metric)
    latest = {}
    bounds = {}
    timezone = ZoneInfo(zone)
    for post, _, row in observations(db, articles, today, only=key):
        content = row["content_id"]
        if content not in bounds:
            bounds[content] = observation_start(db, post["origin"]["action_id"], post, zone)
        stamp = instant(row.get("observed_at"))
        if before_release(row["day"], stamp, bounds[content], timezone):
            continue
        sample = Sample(row, stamp)
        previous = latest.get(content)
        latest[content] = previous.combine(sample) if previous else sample
    return latest


def _item(post, sample):
    item = {"action_id": post["origin"]["action_id"], "title": post["title"], "day": post["day"]}
    if not sample:
        return dict(item, state="missing")
    item["observed_day"] = sample.row["day"]
    if sample.conflict:
        return dict(item, state="conflict")
    if not numeric(sample.row.get("value")):
        return dict(item, state="unknown")
    return dict(item, state="recorded", value=sample.row["value"])


def review(store, db, policy, day, goal):
    if not goal or not policy["enabled"] or policy["paused"]:
        return None
    metric = operating_goals.effective(goal, day).get("review_metric")
    if not metric:
        return None

    start = monday(day)
    review_on = (start + timedelta(days=metric["weekday"] - 1)).isoformat()
    period = dict(revision=goal["revision"], week_start=start.isoformat(), review_on=review_on, due=day >= review_on)
    return _summary(store, db, policy, day, metric, period)


def _summary(store, db, policy, today, metric, period, *, can_enter=True):
    from .measurement_batch import descriptor, evidence_key

    scope = store.scope
    result = dict(topic_id=scope["id"], topic=scope["name"], today=today, **period)
    posts = publication_subject.in_period(store, db, period["week_start"], period.get("week_end", today))
    if posts is None:
        return dict(result, unavailable=True)
    articles = eligible_posts(posts)
    if not articles:
        return None
    samples = _observations(db, articles, today, metric, policy["timezone"])
    items = [_item(post, samples.get(key)) for key, post in articles.items()]
    items.sort(key=lambda item: (item["state"] == "recorded", item["day"]))
    recorded = sum(item["state"] == "recorded" for item in items)
    context = descriptor(store, db, articles, policy, today, metric, period)
    result["evidence_key"] = evidence_key(context["key"])
    if can_enter:
        result["batch"] = context
    return dict(result, items=items, recorded=recorded, pending=len(items) - recorded)


@dataclass
class PlanReviews:
    """One plan render may span topics on different sides of a local Monday."""

    business: str
    epoch: int
    selected: str | None
    goal: dict | None
    current: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    _weeks: dict = field(default_factory=dict)

    def collect(self, store, db, policy, today):
        if (store.scope["archived"] or store.scope["run_epoch"] != self.epoch
                or not policy["enabled"] or policy["paused"]):
            return
        if not self.selected and (group := review(store, db, policy, today, self.goal)):
            self.current.append(group)
        prior = closed_week(db, self.business, today, self.selected, cache=self._weeks)
        if prior and (group := _summary(store, db, policy, today, prior["metric"], prior, can_enter=not self.selected)):
            self.history.append(group)

"""Read-only weekly measurement checklist for the active business's plan."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from . import feedback, operating_goals, publication_subject
from .metric_basis import Basis, numeric
from .metric_samples import Sample, instant
from .topic_feedback_metrics import matches_post


def _monday(day):
    today = date.fromisoformat(day)
    return today - timedelta(days=today.weekday())


def criterion(account, metric):
    if account and metric:
        return Basis("xiaohongshu", account, metric["name"], metric["definition"], metric["unit"], metric["window_hours"])


def focus(objectives, account, day):
    key = criterion(account, objectives.get("review_metric"))
    if key:
        return key, _monday(day).isoformat()


def preset(store, db, post, today):
    goal = operating_goals.read(db, store.scope["business_id"])
    if _monday(today).isoformat() <= post["day"] <= today:
        return operating_goals.effective(goal, today).get("review_metric")


def _eligible_posts(posts):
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


def _observations(db, articles, start, today, metric, zone):
    from .publication_measurements import observation_start

    account = next(iter(articles.values()))["account"]
    key = criterion(account, metric)
    latest = {}
    bounds = {}
    day = start
    while day.isoformat() <= today:
        for _, row in feedback.samples(db, day.isoformat(), only=key):
            content = row["content_id"]
            post = articles.get(content)
            if not post or not matches_post(post, row):
                continue
            if content not in bounds:
                bounds[content] = observation_start(db, post["origin"]["action_id"], post, zone)
            earliest, clock = bounds[content]
            stamp = instant(row.get("observed_at"))
            if row["day"] < earliest:
                continue
            if stamp and clock and stamp.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M") < earliest + " " + clock:
                continue
            sample = Sample(row, stamp)
            previous = latest.get(content)
            latest[content] = previous.combine(sample) if previous else sample
        day += timedelta(days=1)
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

    start = _monday(day)
    review_on = (start + timedelta(days=metric["weekday"] - 1)).isoformat()
    scope = store.scope
    result = dict(topic_id=scope["id"], topic=scope["name"], revision=goal["revision"],
                  week_start=start.isoformat(), today=day, review_on=review_on, due=day >= review_on)
    posts = publication_subject.in_period(store, db, start.isoformat(), day)
    if posts is None:
        return dict(result, unavailable=True)
    articles = _eligible_posts(posts)
    if not articles:
        return None
    observations = _observations(db, articles, start, day, metric, policy["timezone"])
    items = [_item(post, observations.get(key)) for key, post in articles.items()]
    items.sort(key=lambda item: (item["state"] == "recorded", item["day"]))
    recorded = sum(item["state"] == "recorded" for item in items)
    return dict(result, items=items, recorded=recorded, pending=len(items) - recorded)

"""Preview and commit one publication week's manual readings under one topic transaction."""
from collections import defaultdict
import json
import re

from . import feedback, metric_basis, operating_goals, publication_measurements as single, publication_subject
from .operator_memory import identity
from .policy import local_day, stored_policy
from .writing_drafts import DraftConflict

STALE = "业务、账号、发布周口径或作品已变化，请刷新复盘后重新核对"
FIELDS = frozenset({"target_topic", "week_start", "key", "items"})
ENTRY = {"action_id", "day", "time", "value"}


def descriptor(store, db, articles, policy, today, metric, period):
    version = db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]
    # The day, account and frozen manuscript set must survive a round trip.
    # Registering a reading does not itself change the batch's identity.
    posts = sorted((post["key"], post["day"]) for post in articles.values())
    key = identity("weekly-measurements", single.authority(store, db, version), posts,
                   period["week_start"], period["revision"], metric, today, policy["timezone"])
    return {"key": key, "timezone": policy["timezone"]}


def evidence_key(key):
    return identity("weekly-reading", key)


def _period(db, business, today, start, history):
    from .weekly_measurements import closed_week, monday

    if start == monday(today).isoformat():
        goal = operating_goals.read(db, business)
        metric = operating_goals.effective(goal, today).get("review_metric")
        if metric:
            return dict(week_start=start, week_end=today, revision=goal["revision"], metric=metric)
    else:
        previous = closed_week(db, business, today, start if history else None)
        if previous and previous["week_start"] == start:
            return previous
    raise DraftConflict(STALE)


def context(store, db, body, *, history=False):
    from .weekly_measurements import eligible_posts

    if not store.workspace or store.scope["id"] != body["target_topic"]:
        raise DraftConflict(STALE)
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    if not policy["enabled"] or policy["paused"]:
        raise DraftConflict(STALE)
    today = local_day(policy)
    period = _period(db, store.scope["business_id"], today, body["week_start"], history)
    posts = publication_subject.in_period(store, db, period["week_start"], period["week_end"])
    articles = eligible_posts(posts or [])
    metric = period["metric"]
    expected = descriptor(store, db, articles, policy, today, metric, period)["key"]
    if not articles or (evidence_key(expected) if history else expected) != body["key"]:
        raise DraftConflict(STALE)
    return {post["origin"]["action_id"]: post for post in articles.values()}, policy, metric


def _validate(operation, body):
    if operation not in ("preview", "save", "check"):
        raise ValueError("不支持此复盘操作")
    fields = FIELDS | {"review"} if operation == "save" else FIELDS
    if "after" in body:
        fields |= {"after"}
        if (not isinstance(body["after"], str) or not re.fullmatch("[a-f0-9]{64}", body["after"])
                or not isinstance(body.get("items"), list) or len(body["items"]) != 1):
            raise ValueError("请从一篇作品的采样明细开始补录")
    if set(body) != fields or not isinstance(body["items"], list) or not body["items"]:
        raise ValueError("请按复盘口径填写至少一篇作品的读数")
    if operation == "save" and (not isinstance(body["review"], str) or not re.fullmatch("[a-f0-9]{64}", body["review"])):
        raise ValueError("请先预览批量登记内容")
    seen = set()
    for row in body["items"]:
        if (not isinstance(row, dict) or set(row) != ENTRY or not isinstance(row["action_id"], str)
                or not row["action_id"] or row["action_id"] in seen):
            raise ValueError("请核对作品与采样信息，同一篇作品每批只能填写一次")
        seen.add(row["action_id"])


def _samples(db, body, context):
    posts, policy, metric = context
    basis = {k: metric[k] for k in ("name", "definition", "unit", "window_hours")}
    samples = []
    for position, item in enumerate(body["items"], 1):
        post = posts.get(item["action_id"])
        if not post:
            raise DraftConflict(STALE)
        try:
            view = single.view_for(db, post, policy, body["key"])
            form = dict(basis, key=body["key"], day=item["day"], time=item["time"], value=item["value"])
            samples.append(single.measurement(post, view, form))
        except DraftConflict as exc:
            raise DraftConflict(f"本批第 {position} 篇 · {exc}") from exc
        except ValueError as exc:
            raise ValueError(f"本批第 {position} 篇 · {exc}") from exc
    return samples


def _related(db, samples):
    # Resolve each day's exact basis once. Include competing attributions even
    # when the original manuscript is not in this week's visible list.
    by_day = defaultdict(list)
    for sample in samples:
        by_day[sample["day"]].append(sample)
    rows = defaultdict(list)
    for day, entries in by_day.items():
        by_content = {s["content_id"]: s["action_id"] for s in entries}
        by_post = {s["publication_key"]: s["action_id"] for s in entries if s.get("publication_key")}
        for _, row in feedback.samples(db, day, only=metric_basis.basis(entries[0])):
            owners = {by_content.get(row["content_id"]), by_post.get(row.get("publication_key"))}
            for action in owners - {None}:
                rows[action].append(row)
    return rows


def _inspect(db, samples):
    related = _related(db, samples)
    items = []
    for position, sample in enumerate(samples, 1):
        action = sample["action_id"]
        try:
            found, later = single.existing(db, sample, rows=related[action])
        except DraftConflict as exc:
            raise DraftConflict(f"本批第 {position} 篇 · {exc}") from exc
        items.append(dict(action_id=action, state="recorded" if found else "new", later_sample=later))
    return items, identity("measurement-preview", samples, items, related)


def handle(store, operation, body):
    from . import measurement_evidence

    if operation == "evidence":
        return measurement_evidence.week(store, body)
    _validate(operation, body)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if operation == "save" else "BEGIN")
        selected = context(store, db, body)
        samples = _samples(db, body, selected)
        items, proof = _inspect(db, samples)
        if "after" in body and operation != "check" and (operation == "preview" or items[0]["state"] == "new"):
            posts, policy, _ = selected
            measurement_evidence.require_newer(db, posts[samples[0]["action_id"]], samples[0], body["after"],
                                               local_day(policy), policy["timezone"], review=True)
            proof = identity("follow-up", body["after"], proof)
        if operation == "preview":
            return dict(state="preview", items=items, review=identity(body["key"], proof))
        missing = [sample for sample, row in zip(samples, items) if row["state"] == "new"]
        if not missing:
            return dict(state="recorded", saved=0)
        if operation == "check":
            return dict(state="missing", missing=[sample["action_id"] for sample in missing])
        if body["review"] != identity(body["key"], proof):
            raise DraftConflict("预览后读数或原有记录已变化，请重新预览")
        for sample in missing:
            single.insert(store, db, sample)
        return dict(state="saved", saved=len(missing))

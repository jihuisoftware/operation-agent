"""Inspect and retire weekly advice without changing tasks or the original readings."""
import json

from .business_run import active
from .metric_basis import basis, numeric
from .metric_samples import projected
from .operator_memory import identity, records
from .policy import local_day, now_iso, stored_policy
from .store import encoded
from .trial_attribution import ELIGIBLE
from .writing_drafts import DraftConflict

CHANGED = "经营判断或业务已变化，请刷新今日安排后再核对"


def latest(db, business, topic, day):
    # Never filter out a retired week before selecting the newest record.
    # Otherwise withdrawing a direction silently re-enables its predecessor.
    return db.execute(
        """SELECT id,data FROM directory.resources
           WHERE business_id=? AND kind='weekly' AND json_extract(data,'$.topic_id')=?
             AND json_extract(data,'$.day')<=? ORDER BY created DESC,id LIMIT 1""",
        (business, topic, day),
    ).fetchone()


def _references(week):
    keys = week.get("metric_ids") or [item.get("id") for item in week.get("evidence", [])]
    return list(dict.fromkeys(key for key in keys if isinstance(key, str) and key))


def _revision(business, epoch, week):
    # Keep the same request valid for receipt recovery after a successful retirement.
    original = {k: v for k, v in week.items() if k not in ("superseded", "withdrawn_at")}
    return identity("withdraw-weekly", business, epoch, original)


def summaries(db, business, catalog, topic_days, *, historical):
    editable = set()
    if not historical and catalog["current_business_id"] == business:
        editable = {row["id"] for row in catalog["topics"] if row["business_id"] == business and not row["archived"]}
    result = {}
    for week in records(db, business, "weekly"):
        topic = week["topic_id"]
        if topic in result or topic not in topic_days or week["day"] > topic_days[topic]:
            continue
        card = {**week, "evidence_count": len(_references(week))}
        card.pop("metric_ids", None)
        if week.get("superseded"):
            card.pop("next_action", None)
            card.pop("reconsider_if", None)
        elif topic in editable:
            card["withdrawal_key"] = _revision(business, catalog["run_epoch"], week)
        result[topic] = card
    return list(result.values())


def archive(db, business, week):
    """A legacy planner may read the entire live row, ignoring superseded."""
    key = week["id"]
    db.execute("""INSERT INTO directory.resources
                  SELECT business_id,'retired_weekly',id,?,created FROM directory.resources
                  WHERE business_id=? AND kind='weekly' AND id=?""", (encoded(week), business, key))
    marker = {field: week[field] for field in ("id", "topic_id", "day")}
    marker.update(topic=week.get("topic", ""), judgment="指标依据已变化，原周判断已停用",
                  next_action="", reconsider_if="", evidence=[], metric_ids=[], archived_evidence=True, superseded=True)
    if week.get("withdrawn_at"):
        marker.update(judgment="用户已撤回本次判断，请勿沿用", withdrawn_at=week["withdrawn_at"])
    db.execute("UPDATE directory.resources SET data=? WHERE business_id=? AND kind='weekly' AND id=?",
               (encoded(marker), business, key))


def _original(db, business, row):
    week = json.loads(row["data"])
    if week.get("archived_evidence"):
        original = db.execute(
            "SELECT data FROM directory.resources WHERE business_id=? AND kind='retired_weekly' AND id=?",
            (business, row["id"]),
        ).fetchone()
        if not original:
            raise DraftConflict(CHANGED)
        week = json.loads(original[0])
    return week


def withdraw(store, key, body):
    scope = store.scope
    business, topic = scope["business_id"], scope["id"]
    if (set(body) != {"target_topic", "revision", "epoch"} or body["target_topic"] != topic
            or type(body["epoch"]) is not int or body["epoch"] != scope["run_epoch"]):
        raise DraftConflict(CHANGED)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
        row = latest(db, business, topic, local_day(policy))
        if not active(store, db) or not row or row["id"] != key:
            raise DraftConflict(CHANGED)
        week = _original(db, business, row)
        if ((week.get("superseded") and not week.get("withdrawn_at"))
                or week.get("topic_id") != topic or week.get("id") != key
                or body["revision"] != _revision(business, body["epoch"], week)):
            raise DraftConflict(CHANGED)
        if not week.get("withdrawn_at"):
            week.update(superseded=True, withdrawn_at=now_iso())
            archive(db, business, week)
        return {"id": key, "withdrawn_at": week["withdrawn_at"]}


def _source(store, db, metric):
    from .publication_subject import verified
    from .topic_feedback_metrics import matches_post

    action = metric.get("action_id")
    if not isinstance(action, str) or metric["platform"] != "xiaohongshu":
        return None
    row = db.execute("SELECT * FROM actions WHERE kind='publish' AND id=?", (action,)).fetchone()
    post = verified(store, db, row)
    if (post and post["account"] == metric["account_id"] and post["article"] == metric["content_id"]
            and matches_post(post, metric)):
        return action


def evidence(store, key):
    scope = store.scope
    business, topic = scope["business_id"], scope["id"]
    with store.connection() as db:
        db.execute("BEGIN")
        row = db.execute("""SELECT id,data FROM directory.resources
                         WHERE business_id=? AND kind='weekly' AND id=? AND json_extract(data,'$.topic_id')=?""",
                         (business, key, topic)).fetchone()
        if not row:
            raise KeyError("未找到该主题的经营判断")
        week = _original(db, business, row)
        if week.get("topic_id") != topic or week.get("id") != key:
            raise KeyError("原判断不属于此主题")
        refs = _references(week)
        readings = dict(db.execute(f"""SELECT id,data FROM objects WHERE kind='metric'
            AND id IN (SELECT value FROM json_each(?)) AND {ELIGIBLE}""", (encoded(refs),)))
        items, accounts = [], {}
        for ref in refs:
            metric = json.loads(readings[ref]) if ref in readings else None
            if not metric or not basis(metric) or not metric.get("day") or metric["day"] > week["day"]:
                items.append({"unavailable": True})
                continue
            group = accounts.setdefault((metric["platform"], metric["account_id"]), len(accounts) + 1)
            item = {k: metric.get(k) for k in ("name", "unit", "definition", "platform", "day", "window_hours")}
            value = metric.get("value")
            item.update(account_group=group, value=value if numeric(value) else None, **projected(metric))
            if action := _source(store, db, metric):
                item["action_id"] = action
            items.append(item)
    return {"business_id": business, "topic_id": topic, "id": key, "items": items,
            "withdrawn_at": week.get("withdrawn_at"), "superseded": bool(week.get("superseded"))}

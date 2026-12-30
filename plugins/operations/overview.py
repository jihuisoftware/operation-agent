"""Small read model for the Profile overview; never load collected source bodies."""
import json

from .attention import counts as pending_counts
from .blueprints import timeline
from .login_status import catalog as login_catalog
from .policy import local_day, now_iso
from .publication_status import PLATFORM_PUBLISHED_SQL
from .run_scope import daily_activity
from .store_reads import worker_status


def overview(store):
    version, policy = store.policy()
    paused = policy['paused'] or bool(store.workspace and store.workspace.blocked(store.scope))
    day = local_day(policy)
    from . import messages
    messages.initialize(store)
    with store.connection() as db:
        db.execute("BEGIN")
        counts = _counts(store, db, day)
        trend = activity_trend(db, day)
        activity = daily_activity(db, day)
        counts["model_calls"] = sum(activity["roles"].values())
        pending = pending_counts(store, db, day)
        runs = [dict(row) for row in db.execute(
            "SELECT id,stage,state,substr(detail,1,600) AS detail,started,ended FROM runs "
            "WHERE day=? ORDER BY started DESC,rowid DESC LIMIT 6", (day,))]
        publications = [dict(row) for row in db.execute(
            "SELECT id,created,state,json_extract(data,'$.content.title') AS title,"
            "json_extract(data,'$.account_id') AS account_id,json_extract(result,'$.url') AS url,"
            "json_extract(result,'$.publication.content') AS content_state "
            f"FROM actions WHERE day=? AND kind='publish' AND {PLATFORM_PUBLISHED_SQL} "
            "ORDER BY created DESC,rowid DESC LIMIT 4", (day,))]
        from .report_reader import latest_daily
        report = latest_daily(db, day)
        online = worker_status(db)["online"]
    from .pause_origin import project_runs
    runs = project_runs(store, runs)
    scheduled = timeline(policy) if policy["enabled"] and not paused else []
    login = login_catalog(store)
    return {
        "day": day, "timezone": policy["timezone"], "updated_at": now_iso(), "version": version,
        "scope": {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]} if store.scope else None,
        "topic": policy["topic"], "goal": policy["goal"], "enabled": policy["enabled"],
        "paused": paused, "online": online, "counts": counts, "pending": pending,
        "trend": trend, "runs": runs, "publications": publications, "report": dict(report) if report else None,
        "model_activity": activity, "supports_model_usage": True,
        "schedule": sorted(scheduled, key=lambda row: row["next_at"])[:6],
        "analysis": _analysis(store, policy),
        "platforms": login["platforms"], "platform_worker_online": login["worker_online"],
    }


def _counts(store, db, day):
    from .topic_feedback import current
    rows = db.execute(
        "SELECT kind,json_extract(data,'$.state') AS state,count(*) AS n FROM objects "
        "WHERE json_extract(data,'$.day')=? AND kind IN ('source','content') GROUP BY kind,state", (day,))
    counts = {"sources": 0, "sources_read": 0, "content": 0, "topics": 0, "published": 0, "interactions": 0}
    for row in rows:
        if row["kind"] == "source":
            counts["sources"] += row["n"]
            if row["state"] == "read":
                counts["sources_read"] += row["n"]
        else:
            counts["content"] += row["n"]
    brief = db.execute(
        "SELECT coalesce(json_array_length(data,'$.result.feedback_topics'),json_array_length(data,'$.result.topics')),"
        "data -> '$.result.publication_feedback' FROM objects WHERE kind='brief' "
        "AND json_extract(data,'$.day')=? ORDER BY created DESC,rowid DESC LIMIT 1", (day,)).fetchone()
    if brief and (not brief[1] or current(store, db, json.loads(brief[1]))):
        counts["topics"] = brief[0] or 0
    for row in db.execute(
        "SELECT kind,count(*) AS n FROM actions WHERE day=? AND "
        f"((kind='publish' AND {PLATFORM_PUBLISHED_SQL}) OR (kind!='publish' AND state IN ('published','confirmed'))) GROUP BY kind", (day,)):
        if row["kind"] == "publish":
            counts["published"] += row["n"]
        elif row["kind"] in {"comment", "reply", "dm", "follow"}:
            counts["interactions"] += row["n"]
    return counts


def _analysis(store, policy):
    with store.connection() as db:
        return [dict(r) for r in db.execute("SELECT id,kind,json_extract(data,'$.created') AS created,json_extract(data,'$.detail') AS detail "
                "FROM objects WHERE kind IN ('analytics_report','industry_report') AND json_extract(data,'$.scope_topic') COLLATE ops_topic=? ORDER BY created DESC LIMIT 2", (policy['topic'],))]


def activity_trend(db, day):
    """Count confirmed actions on the ledger's own operating day, including quiet days."""
    from datetime import date, timedelta

    end = date.fromisoformat(day)
    days = {(end - timedelta(days=i)).isoformat(): {"published": 0, "interactions": 0} for i in reversed(range(7))}
    for stamp, kind, count in db.execute(
        "SELECT day,kind,count(*) FROM actions WHERE day BETWEEN ? AND ? AND "
        f"((kind='publish' AND {PLATFORM_PUBLISHED_SQL}) OR "
        "(kind IN ('comment','reply','follow','dm') AND state IN ('published','confirmed'))) GROUP BY day,kind",
        (min(days), day),
    ):
        if stamp in days:
            days[stamp]["published" if kind == "publish" else "interactions"] += count
    return [{"day": stamp, **values} for stamp, values in days.items()]

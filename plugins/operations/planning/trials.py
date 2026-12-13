"""A pilot may replace at most one normal draft in seven local days per topic."""

from datetime import date, timedelta
import json


def choose(store, day, trials):
    start = (date.fromisoformat(day) - timedelta(days=6)).isoformat()
    with store.connection() as db:
        last = dict(
            db.execute(
                """SELECT json_extract(data,'$.candidate_id'),max(json_extract(data,'$.day'))
                     FROM objects WHERE kind='platform_draft' AND json_extract(data,'$.debug_id') IS NULL
                     AND json_extract(data,'$.day')<=? GROUP BY 1""",
                (day,),
            )
        )
    if any(value >= start for value in last.values()):
        return None
    eligible = [
        r for r in trials if not r.get("awaiting_renewal") and day < r["review_on"]
    ]
    return min(
        eligible,
        key=lambda r: (last.get(r["id"], ""), r.get("started", ""), r["id"]),
        default=None,
    )


def confirm(store, day, row):
    from ..outcomes import StageSkipped
    from ..daily_tasks import manuscripts

    if not choose(store, day, [row]):
        raise StageSkipped("试运营已到复盘日或本周已试稿，保留常规写稿额度")
    if len(manuscripts(store, day)[0]) >= store.policy()[1]["draft_goal"]:
        raise StageSkipped("当日写稿额度已用完")
    with store.workspace.connection() as db:
        raw = db.execute(
            "SELECT data FROM resources WHERE business_id=? AND kind='candidate' AND id=?",
            (store.scope["business_id"], row["id"]),
        ).fetchone()
        if not raw or json.loads(raw[0])["revision"] != row["revision"]:
            raise StageSkipped("试运营已变化，请重新安排")

"""A pilot may replace at most one normal draft in seven local days per topic."""

from datetime import date, timedelta
import json


def choose(store, day, trials):
    with store.connection() as db:
        return choose_in(db, day, trials)


def choose_in(db, day, trials):
    start = (date.fromisoformat(day) - timedelta(days=6)).isoformat()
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


def content_reserved(db, day, epoch):
    from ..experiment_assignment import HUMAN_CHOICE

    return db.execute(
        "SELECT 1 FROM operator_tasks t WHERE t.day=? AND epoch=? AND stage='content' "
        f"AND (state!='ready' OR instruction!='' OR {HUMAN_CHOICE}) AND NOT EXISTS "
        "(SELECT 1 FROM runs r WHERE r.stage=t.stage AND r.day=t.day AND r.slot=t.slot) LIMIT 1",
        (day, epoch),
    ).fetchone() is not None


def capacity(db, day, row, goal):
    from ..outcomes import StageSkipped
    from ..daily_tasks import manuscripts_in

    if not choose_in(db, day, [row]):
        raise StageSkipped("试运营已到复盘日或本周已试稿，保留常规写稿额度")
    if len(manuscripts_in(db, day)[0]) >= goal:
        raise StageSkipped("当日写稿额度已用完")


def current(store, db, key):
    from ..outcomes import StageSkipped

    raw = db.execute("SELECT data FROM directory.resources WHERE business_id=? AND kind='candidate' AND id=?",
                     (store.scope["business_id"], key)).fetchone()
    row = json.loads(raw[0]) if raw else None
    if not row or row["status"] != "trial" or row["topic_id"] != store.scope["id"]:
        raise StageSkipped("平台试运营已停止")
    return row


def confirm(store, day, row):
    from ..outcomes import StageSkipped
    from ..policy import stored_policy

    with store.connection() as db:
        db.execute("BEGIN")
        policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
        capacity(db, day, row, policy["draft_goal"])
        if current(store, db, row["id"])["revision"] != row["revision"]:
            raise StageSkipped("试运营已变化，请重新安排")

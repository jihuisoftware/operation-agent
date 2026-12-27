"""Outstanding actions from earlier operating dates, without their private payloads."""

from datetime import date
import json

from ..attention import SOURCES
from ..policy import local_day, stored_policy
from .quality import annotate

# Use the same evidence boundary as the overview. The action date determines
# inclusion; it is not a substitute for a missing start of the current wait.
PENDING = f"""state IN ('submitted','unknown') AND day < ?
    AND date(day,'+0 days')=day AND coalesce(json_extract(data,'$.debug_id'),'') IN ('',0)
    AND {SOURCES["unverified"][1]}"""


def summary(db, day):
    count, publications, oldest = db.execute(
        f"SELECT count(*),count(*) FILTER (WHERE kind='publish'),min(day) FROM actions WHERE {PENDING}",
        (day,),
    ).fetchone()
    return dict(
        day=day, count=count, publications=publications, interactions=count - publications, oldest_day=oldest
    )


def listing(store, before, day):
    with store.connection() as db:
        db.execute("BEGIN")
        settings = db.execute("SELECT data FROM settings WHERE id=1").fetchone()
        today = local_day(stored_policy(json.loads(settings[0])))
        cutoff = date.fromisoformat(day).isoformat() if day else today
        if cutoff > today:
            raise ValueError("请选择不晚于本主题今天的运营日")
        info = summary(db, cutoff)
        rows = db.execute(
            f"""SELECT rowid AS cursor,id,kind,state,day,created FROM actions
                WHERE {PENDING} AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT 26""",
            (cutoff, before, before),
        ).fetchall()
        items = [dict(row) for row in rows[:25]]
        annotate(db, items)
        for item in items:
            if item["kind"] == "dm":
                # Private-message reconciliation is bound to the original conversation.
                del item["id"]
    scope = store.scope
    owner = dict(business_id=scope["business_id"], topic_id=scope["id"]) if scope else None
    return dict(
        scope=owner,
        day=cutoff,
        total=info["count"],
        items=items,
        next=items[-1]["cursor"] if len(rows) > 25 else None,
    )

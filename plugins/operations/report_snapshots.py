"""Store each immutable snapshot and the exact detail used to produce it."""
import json
import uuid

from .policy import now_iso


def find(store, kind, identity):
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind=?", (identity, kind)).fetchone()
    return {**json.loads(row[0]), "id": identity} if row else None


def save(store, kind, identity, data, full_markdown, observations):
    details_id = "report-detail:" + identity
    with store.connection() as db:
        # An earlier release could save the detail without its snapshot.
        # Keep that evidence untouched and never pair it with a new summary.
        if db.execute("SELECT 1 FROM objects WHERE id=?", (details_id,)).fetchone():
            details_id += ":" + uuid.uuid4().hex
    detail = {"day": data["day"], "report_id": identity, "markdown": full_markdown,
              "created": now_iso(), "resume_attempt": data["resume_attempt"], "phase": data["phase"],
              "pause_observations": observations}
    store.put(kind, {**data, "details_id": details_id}, identity, report_detail=detail)
    # A concurrent first writer owns both the summary and its link.
    saved = find(store, kind, identity)
    if not saved:
        raise ValueError("日报编号已被其他记录占用，未生成日报")
    return saved

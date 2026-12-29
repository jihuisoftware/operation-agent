"""A technical retry may re-inspect a rendered image, never repeat a paid dispatch."""
import json

from . import designer_jobs as jobs
from .designer_apply import verified


def recover(store, job, brief):
    if not (job.get("automatic") and job["kind"] == "content" and job.get("feedback")):
        return False
    with store.connection() as db:
        draft = jobs.current(db, job)
        if not draft.get("cover_technical") or not draft.get("cover_error"):
            return False
        row = db.execute("""
            SELECT data FROM objects WHERE kind=? AND id!=?
            AND json_extract(data,'$.origin_id')=? AND json_extract(data,'$.kind')='content'
            AND json_extract(data,'$.automatic')=1 ORDER BY rowid DESC LIMIT 1
        """, (jobs.KIND, job["id"], job["origin_id"])).fetchone()
        previous = json.loads(row[0]) if row else {}
        if not reusable(job, previous, brief, draft):
            return False
        last = previous["rounds"][-1]
        candidate = {key: last[key] for key in ("asset_id", "design", "panel", "background")}
        verified(store, db, {**job, **candidate, "state": "completed"})
    from .cover_assessment import choose
    from .designer_workflow import review_round, finish_round
    job.update(candidate, rechecked_job=previous["id"], renderer_version=previous.get("renderer_version"))
    store.progress("复检已生成的封面，不重新生成底图")
    result = review_round(store, job, brief, candidate["asset_id"], "复检原候选封面")
    if result.get("pass") is True:
        return choose(store, job, "原候选封面复检通过")
    finish_round(store, job, result, False, True)
    return True


def reusable(job, previous, brief, draft):
    if not previous.get("technical") or previous.get("state") != "failed" or previous.get("dispatch_pending"):
        return False
    if not previous.get("rounds") or not previous["rounds"][-1]["review"].get("technical"):
        return False
    if any(previous.get(key) != job.get(key) for key in ("version", "revision", "spec")):
        return False
    return brief["body"] == (previous.get("excerpt") or draft["body"][:6000])

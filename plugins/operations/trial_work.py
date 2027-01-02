"""Resolve a trial's own publication independently of the recent manuscript list."""
import json

from . import operator_memory, trial_application, trial_attribution, trial_handoffs

STALE = "试验或作品已变化，请刷新运营经验后重新核对"


def _works(store, db, experience=None):
    # The run proves which task produced the draft. A matching title, day or
    # account alone is never sufficient to expose another work's decision.
    return db.execute(
        """SELECT e.id AS experience,json_extract(e.data,'$.revision') AS revision,t.id AS task,
                  d.id,d.data,p.data AS publication,b.data AS basis
           FROM directory.resources e
           JOIN operator_tasks t ON t.id=json_extract(e.data,'$.trial_task_id')
           JOIN runs r ON r.day=t.day AND r.stage=t.stage AND r.slot=t.slot
           JOIN objects d ON d.kind='platform_draft' AND json_extract(d.data,'$.run_id')=r.id
           LEFT JOIN objects p ON p.kind='platform_receipt' AND p.id='receipt:'||d.id
           LEFT JOIN objects b ON b.kind='trial_basis' AND b.id='trial-basis:'||d.id
           WHERE e.business_id=? AND e.kind='experience' AND json_extract(e.data,'$.topic_id')=?
             AND json_extract(e.data,'$.status') IN ('observing','adopted')
             AND json_type(e.data,'$.experiment')='object' AND t.stage='trial'
             AND json_extract(d.data,'$.content_id') IS NULL
             AND json_extract(d.data,'$.debug_id') IS NULL
             AND coalesce(json_extract(d.data,'$.restored_trial'),0)=0
             AND (? IS NULL OR e.id=?)""",
        (store.scope["business_id"], store.scope["id"], experience, experience),
    )


def _view(store, db, source):
    if not source["publication"]:
        return {"state": "unpublished"}, None
    draft = json.loads(source["data"])
    receipt = json.loads(source["publication"])
    basis = json.loads(source["basis"] or "{}")
    evidence = trial_application.link(db, store.scope, source["id"], draft, receipt, basis)
    if not evidence or evidence.row["id"] != source["experience"]:
        return {"state": "unavailable"}, None
    candidate = trial_handoffs.candidate(store, db, draft)
    review = trial_application.describe(store, db, draft, candidate, receipt, evidence)
    disputed = trial_attribution.issues(receipt.get("web_check", {}))
    summary = {"state": "disputed" if disputed else evidence.state, "version": review["version"]}
    return summary, (draft, receipt, review, evidence)


def summaries(store, db):
    result = {}
    for source in _works(store, db):
        key = (store.scope["id"], source["experience"], source["task"], source["revision"])
        if key in result:
            result[key] = {"state": "unavailable"}
        else:
            result[key] = _view(store, db, source)[0]
    return result


def annotate(experiences, works):
    for row in experiences:
        key = (row["topic_id"], row["id"], row.get("trial_task_id"), row["revision"])
        if work := works.get(key):
            row["trial_work"] = work
            if work["state"] != "applied" and row.get("guidance") in ("prefer", "avoid"):
                row.update(guidance="observe", outcome="原试验暂不用于改排，需核对作品采用情况")


def _history(db, key, evidence):
    saved = evidence.basis.get("application", {})
    if saved.get("stamp") != evidence.stamp:
        return []
    return [dict(at=at, state=state) for at, state in db.execute(
        """SELECT at,json_extract(data,'$.state') FROM events WHERE kind='trial_application'
           AND json_extract(data,'$.content_id')=? AND json_extract(data,'$.experience_id')=?
           AND json_extract(data,'$.sequence')<=? ORDER BY id DESC LIMIT 20""",
        (key, evidence.row["id"], saved["sequence"]),
    )]


def details(store, key, revision, version):
    owner = operator_memory.experience_owner(store, key)
    with owner.connection() as db:
        db.execute("BEGIN")
        records = _works(owner, db, key).fetchmany(2)
        if len(records) != 1 or records[0]["revision"] != revision:
            raise ValueError(STALE)
        source = records[0]
        summary, linked = _view(owner, db, source)
        if not linked or summary["version"] != version:
            raise ValueError(STALE)
        draft, receipt, review, evidence = linked
        return dict(id=source["id"], revision=receipt["revision"], title=draft["title"],
                    day=draft["day"], publication_day=receipt["day"], publication_account=evidence.author,
                    publication_url=receipt["url"], application=review, history=_history(db, source["id"], evidence))

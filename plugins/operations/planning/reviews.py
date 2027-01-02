"""Use identical eligibility rules for ranking, model admission and actual reviews."""

import json

SCHEMA = """
CREATE INDEX IF NOT EXISTS experience_trial_tasks ON resources(
 business_id,json_extract(data,'$.topic_id'),json_extract(data,'$.trial_task_id')) WHERE kind='experience';
CREATE INDEX IF NOT EXISTS resource_review_day ON resources(
 business_id,json_extract(data,'$.topic_id'),json_extract(data,'$.review_on'))
 WHERE kind IN ('candidate','experience');
CREATE INDEX IF NOT EXISTS daily_comparison_day ON resources(
 business_id,json_extract(data,'$.topic_id'),json_extract(data,'$.evidence[0].day'))
 WHERE kind='experience' AND json_extract(data,'$.category')='内容实验';
"""
DUE = """ FROM directory.resources WHERE business_id=:business AND kind IN ('candidate','experience')
    AND json_extract(data,'$.topic_id')=:topic AND json_extract(data,'$.review_on')<=:day
    AND json_extract(data,'$.status') IN ('observing','adopted','trial')
    AND coalesce(json_extract(data,'$.awaiting_renewal'),0)=0 AND coalesce(json_extract(data,'$.question'),'')=''
    AND coalesce(json_extract(data,'$.unverified_metric'),0)=0
    AND coalesce(json_extract(data,'$.last_review'),'')!=:day
    AND coalesce(nullif(json_extract(data,'$.valid_until'),''),:day)>=:day"""


def params(store, day):
    return {"business":store.scope["business_id"],"topic":store.scope["id"],"day":day}


def count(store, db, day):
    return db.execute("SELECT count(*)" + DUE, params(store, day)).fetchone()[0]


def items(store, db, day):
    return [
        json.loads(row[0])
        for row in db.execute(
            "SELECT data"
            + DUE
            + " ORDER BY json_extract(data,'$.review_on'),id LIMIT 12",
            params(store, day),
        )
    ]


def retrospective(store, db, day, due, metrics, result):
    """Attach observations for this topic; operator preferences require an explicit choice."""
    from datetime import date, timedelta

    from ..operator_memory import save
    from ..policy import now_iso

    business = store.scope["business_id"]
    findings = {r["id"]: r for r in due}
    measure = {r["id"]: r for r in metrics}
    reviewed = {
        item["id"]: item
        for item in result
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    for key in list(findings)[:12]:
        item = reviewed.get(key, {"id": key})
        prior = findings[key]
        kind = "candidate" if "trial_task" in prior else "experience"
        live = db.execute(
            "SELECT data FROM directory.resources WHERE business_id=? AND kind=? AND id=?",
            (business, kind, prior["id"]),
        ).fetchone()
        if not live:
            continue
        row = json.loads(live[0])
        if row["revision"] != prior["revision"]:
            continue
        refs = item.get("metric_ids", [])
        if not isinstance(refs, list) or any(
            not isinstance(k, str) or k not in measure for k in refs
        ):
            refs = []
        from ..operator_experiments import comparable_refs

        refs = comparable_refs(prior, refs, measure)
        if kind == "candidate" and refs:
            from ..metric_corrections import superseded_platform_refs

            if superseded_platform_refs(db, refs):
                refs = []
        if prior.get("experiment"):
            row["comparisons"] = prior.get("comparisons", [])
            from ..operator_experiments import record_outcome

            refs = record_outcome(row, prior, measure, day)
            if refs:
                sample = row["observations"][-1]
                recommendation = {
                    "observe": "继续观察",
                    "prefer": "优先小范围复用",
                    "avoid": "避免重复",
                }[row["guidance"]]
                item = {
                    "conclusion": f"{sample['definition']} · 观察 {sample['window_hours']} 小时，试验组 {sample['samples'][0]} 篇均值 {sample['value']}{sample['unit']}，对照组 {sample['samples'][1]} 篇均值 {sample['baseline']}{sample['unit']}。{recommendation}"
                }
        if kind == "candidate":
            row["awaiting_renewal"] = True
        if prior.get("experiment"):
            row["outcome"] = {
                "avoid": "负面经验",
                "prefer": "可复用经验",
                "observe": "待验证",
            }[row["guidance"]]
        row.update(
            last_review=day,
            review_on=row["review_on"]
            if kind == "candidate"
            else (date.fromisoformat(day) + timedelta(days=7)).isoformat(),
            conclusion=str(item.get("conclusion", ""))[:500]
            if refs
            else prior.get("timing_note") or "可比指标不足，继续观察",
            metric_ids=refs,
            revision=row["revision"] + 1,
        )
        save(db, business, kind, row)
        if kind == "candidate":
            from ..operator_memory import identity

            key = identity("platform_review", row["id"], day)
            save(
                db,
                business,
                "experience",
                {
                    "id": key,
                    "category": "平台特点",
                    "platform": row["platform"],
                    "topic_id": row["topic_id"],
                    "created": now_iso(),
                    "statement": row["conclusion"],
                    "evidence": [measure[k] for k in refs],
                    "status": "observing",
                    "assets": [],
                    "revision": 1,
                    "candidate_id": row["id"],
                },
            )

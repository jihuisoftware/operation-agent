"""Link one-off trials to the actual manuscripts and comparable observations."""

from datetime import date, timedelta
import json


def specification(row, body, day):
    variable = str(body.get("variable") or row["statement"]).strip()
    metric = str(body.get("metric") or "有效咨询").strip()
    control = str(body.get("control") or "").strip()
    review_on = (
        body.get("review_on")
        or (date.fromisoformat(day) + timedelta(days=7)).isoformat()
    )
    if date.fromisoformat(review_on) <= date.fromisoformat(day):
        raise ValueError("复盘日期需晚于试验开始日")
    if (
        not variable
        or len(variable) > 800
        or not metric
        or len(metric) > 100
        or len(control) > 256
    ):
        raise ValueError("请填写本次改动、观察指标及可选的对照稿件")
    row["review_on"] = review_on
    return {
        "hypothesis": row["statement"],
        "direction": "lower" if body.get("direction") == "lower" else "higher",
        "variable": variable,
        "metric": metric,
        "control": control,
        "start": day,
        "review_on": review_on,
    }


def evidence_for_review(store, row, metrics):
    trial = row.get("experiment")
    if not trial:
        return []
    with store.connection() as db:
        outputs = db.execute(
            """SELECT c.id FROM objects c JOIN runs r ON r.id=json_extract(c.data,'$.run_id')
               JOIN operator_tasks t ON t.slot=r.slot AND t.day=r.day AND t.stage=r.stage
               WHERE t.id=? AND c.kind IN ('content','platform_draft')""",
            (row.get("trial_task_id"),),
        ).fetchall()
    subjects = {r["id"] for r in outputs}
    with store.connection() as db:
        subjects.update(
            r[0]
            for r in db.execute(
                """SELECT c.id FROM objects c JOIN objects b ON b.id=json_extract(c.data,'$.selected_topic.brief_id')
               JOIN runs r ON r.id=json_extract(b.data,'$.run_id') JOIN operator_tasks t ON t.day=r.day
               AND t.slot=r.slot AND t.stage=r.stage WHERE t.id=? AND c.kind='content' AND b.kind='brief'""",
                (row.get("trial_task_id"),),
            )
        )

    groups = {}
    since = row["observations"][-1]["day"] if row.get("observations") else ""
    for observation in sorted(metrics, key=lambda r: r.get("day") or "", reverse=True):
        if (observation.get("day") or "") <= since:
            continue
        if observation["name"] != trial["metric"] or not observation["definition"]:
            continue
        if (
            type(observation["value"]) not in (int, float)
            or not observation["content_id"]
        ):
            continue
        if not all(
            isinstance(observation.get(k), str) and observation[k].strip()
            for k in ("definition", "content_id", "platform")
        ):
            continue
        if not isinstance(observation.get("unit") or "", str):
            continue
        if row["platform"] and observation.get("platform") != row["platform"]:
            continue
        key = (
            observation["definition"],
            observation.get("unit") or "",
            observation["platform"],
            str(observation.get("account_id") or ""),
        )
        groups.setdefault(key, {}).setdefault(observation["content_id"], observation)
    comparisons = []
    for (definition, unit, platform, account), points in groups.items():
        observed = [
            v
            for k, v in points.items()
            if k in subjects and (v.get("day") or "") >= trial["start"]
        ]
        controls = [
            v
            for k, v in points.items()
            if k not in subjects
            and (not trial["control"] or k == trial["control"])
            and (v.get("day") or "") >= trial["start"]
        ]
        if observed and controls:
            comparisons.append(
                {
                    "definition": definition,
                    "unit": unit,
                    "platform": platform,
                    "account_id": account,
                    "sample_size": len(observed) + len(controls),
                    "observed": [v["id"] for v in observed],
                    "controls": [v["id"] for v in controls],
                }
            )
    return comparisons


def comparable_refs(prior, refs, measure):
    if prior.get("experiment"):
        for group in prior.get("comparisons", []):
            if set(refs).intersection(group["observed"]) and set(refs).intersection(
                group["controls"]
            ):
                return [
                    k for k in refs if k in group["observed"] or k in group["controls"]
                ]
        return []
    if "trial_task" in prior:
        return [
            key
            for key in refs
            if measure[key].get("content_id") in prior.get("trial_subjects", [])
            and measure[key].get("platform") == prior["platform"]
            and type(measure[key].get("value")) in (float, int)
            and measure[key].get("definition")
            and (measure[key].get("day") or "") >= prior.get("started", "")[:10]
        ]
    return refs


def learning_history(db, business, key):
    versions = []
    for raw, stamp in db.execute(
        "SELECT data,created FROM resources WHERE business_id=? AND kind='experience_version' "
        "AND json_extract(data,'$.id')=? ORDER BY json_extract(data,'$.revision') DESC",
        (business, key),
    ):
        past = json.loads(raw)
        if past["status"] != "removed":
            versions.append(
                {
                    "revision": past["revision"],
                    "statement": past["statement"],
                    "status": past["status"],
                    "at": stamp,
                    "conclusion": past.get("conclusion"),
                    "choice_reason": past.get("choice_reason"),
                }
            )
    return versions


def weekly(store, day, metrics, proposal):
    """One grounded business recommendation per topic and ISO week."""
    from .business_run import active
    from .operator_memory import identity, save

    if not store.workspace or not isinstance(proposal, dict):
        return
    material = {r["id"]: r for r in metrics}
    refs = proposal.get("metric_ids")
    if (
        not isinstance(refs, list)
        or not refs
        or not all(isinstance(k, str) and k in material for k in refs)
    ):
        return
    fields = ("judgment", "next_action", "reconsider_if")
    if not all(
        isinstance(proposal.get(k), str) and proposal[k].strip() for k in fields
    ):
        return
    week = date.fromisoformat(day).isocalendar()[:2]
    business = store.scope["business_id"]
    key = identity("weekly", week, store.scope["id"])
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            not active(store, db)
            or db.execute(
                "SELECT 1 FROM resources WHERE business_id=? AND kind='weekly' AND id=?",
                (business, key),
            ).fetchone()
        ):
            return
        save(
            db,
            business,
            "weekly",
            {
                "id": key,
                "day": day,
                "topic_id": store.scope["id"],
                "topic": store.scope["name"],
                **{k: proposal[k][:500] for k in fields},
                "evidence": [material[k] for k in refs[:6]],
            },
        )


def report_lines(store, day):
    if not store.workspace:
        return []
    from .operator_memory import records

    with store.workspace.connection() as db:

        def todays(kind, field):
            return [
                r
                for r in records(db, store.scope["business_id"], kind)
                if r.get(field) == day
                and r["topic_id"] == store.scope["id"]
                and r.get("status") != "removed"
            ]

        observations = todays("experience", "last_review")
        decisions = todays("weekly", "day")
    from .business_strategy import context

    strategy = context(store, day)
    lines = []
    for topic in strategy.get("topics", []):
        if topic["topic_id"] == store.scope["id"]:
            lines.append("经营重点　" + topic["direction"])
            if topic.get("quality"):
                lines.append(topic["quality"])
            if topic.get("feedback"):
                lines.append(topic["feedback"])
            lines.extend(
                f"{s['dimension']} · {s['name']} 近七日篇均 {s['value']}{s['unit']}，样本 {s['samples'][1]} 篇"
                for s in topic["signals"]
            )
    for item in decisions:
        lines.extend(
            [
                f"本周判断　{item['judgment']}",
                f"下一步　{item['next_action']}",
                f"调整条件　{item['reconsider_if']}",
            ]
        )
    for item in observations[:6]:
        lines.append(f"复盘　{item['statement']} · {item['conclusion']}")
    return lines


def record_outcome(row, prior, measures, day):
    """Two independent observation windows are needed before a trial can guide planning."""
    from statistics import mean

    trial = prior.get("experiment")
    if not trial:
        return
    row["guidance"] = "observe"
    previous = row.get("observations", [])
    used = {key for sample in previous for key in sample["metric_ids"]}
    for comparison in prior.get("comparisons", []):
        sample_ids = comparison["observed"] + comparison["controls"]
        if used.intersection(sample_ids):
            continue
        current = [measures[k] for k in sample_ids]
        if any(
            not v.get("day") or v["day"] > day or v["day"] < trial["start"]
            for v in current
        ):
            continue
        if previous and min(v["day"] for v in current) <= previous[-1]["day"]:
            continue
        outcome = mean(measures[k]["value"] for k in comparison["observed"])
        baseline = mean(measures[k]["value"] for k in comparison["controls"])
        label = (
            "higher"
            if outcome > baseline
            else "lower"
            if outcome < baseline
            else "equal"
        )
        previous.append(
            {
                "day": day,
                "metric_ids": sample_ids,
                "value": round(outcome, 3),
                "baseline": round(baseline, 3),
                "result": label,
                "unit": comparison["unit"],
                "definition": comparison["definition"],
                "platform": comparison["platform"],
                "account_id": comparison.get("account_id",""),
            }
        )
        row["observations"] = previous[-8:]
        recent = previous[-2:]
        if len(recent) == 2 and all(
            recent[0].get(k,"") == recent[1].get(k,"")
            for k in ("result", "unit", "definition", "platform","account_id")
        ):
            positive = trial.get("direction", "higher")
            row["guidance"] = (
                "observe"
                if label == "equal"
                else "prefer"
                if positive == label
                else "avoid"
            )
        else:
            row["guidance"] = "observe"
        return sample_ids
    return []


def lessons(store, day):
    """Only apply trial findings to later planning; approvals and durable preferences stay human-owned."""
    if not store.workspace:
        return []
    with store.workspace.connection() as db:
        rows = [
            json.loads(r[0])
            for r in db.execute(
                """SELECT data FROM resources
              WHERE business_id=? AND kind='experience' AND json_extract(data,'$.topic_id')=?
              AND json_extract(data,'$.status') IN ('observing','adopted')
              AND json_extract(data,'$.guidance') IN ('prefer','avoid')
              AND json_extract(data,'$.last_review')<? AND coalesce(nullif(json_extract(data,'$.valid_until'),''),?)>=?
              ORDER BY created DESC LIMIT 6""",
                (store.scope["business_id"], store.scope["id"], day, day, day),
            )
        ]
    return [
        {
            "id": r["id"],
            "variable": r["experiment"]["variable"],
            "metric": r["experiment"]["metric"],
            "guidance": r["guidance"],
            "observations": r["observations"][-2:],
        }
        for r in rows
    ]

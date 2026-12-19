"""Review the available operating decisions with attributable, bounded evidence."""

import json
import re
from datetime import date, datetime, timedelta


from .strategy.choices import select

from .business_run import active
from .operator_decisions import ADJUSTABLE, history
from .operator_memory import save
from .planning import reviews
from .policy import now_iso


RETRY_DELAYS = (timedelta(minutes=2), timedelta(minutes=10))


def _retry_slot(store, db, run, now, attempts):
    if run["state"] != "failed" or not run["ended"] or attempts > len(RETRY_DELAYS):
        return None
    if now < datetime.fromisoformat(run["ended"]) + RETRY_DELAYS[attempts - 1]:
        return None
    # Require a failed transport receipt from this exact run. Never infer a
    # retry from arbitrary error text, or carry a claim into another business run.
    receipt = db.execute(
        """SELECT json_extract(e.data,'$.kind'),json_extract(e.data,'$.status_code')
           FROM operator_tasks t JOIN events e ON e.kind='model_service_error'
           WHERE t.epoch=? AND t.day=? AND t.stage=? AND t.slot=? AND t.state='ready'
           AND t.policy_version=? AND t.policy_version=(SELECT version FROM settings WHERE id=1)
           AND json_extract(e.data,'$.run_id')=? ORDER BY e.id DESC LIMIT 1""",
        (store.scope["run_epoch"], run["day"], run["stage"], run["slot"], run["version"], run["id"]),
    ).fetchone()
    if not receipt:
        return None
    kind, status = receipt
    # Older model_service_error receipts only omitted HTTP status for transport errors.
    if kind is None and status in (None, 408, 504):
        kind = "network" if status is None else "timeout"
    if kind not in ("sleep", "network", "timeout"):
        return None
    from .model_auth import route_key

    if db.execute(
        "SELECT 1 FROM directory.model_auth_state WHERE route=? AND blocked=1",
        (route_key("text"),),
    ).fetchone():
        return None
    return run["stage"], f"operator:{run['stage']}:retry:{attempts}"


def planning_slot(store, policy, day, entries, now):
    """Only a successful study can unlock one additional decision pass."""
    from .model_budget import remaining_calls

    with store.connection() as db:
        runs = db.execute(
            """SELECT id,day,stage,slot,state,version,started,ended FROM runs
               WHERE day=? AND stage IN ('study','replan')
               AND (slot='operator:'||stage OR slot GLOB 'operator:'||stage||':retry:*')
               ORDER BY rowid""",
            (day,),
        ).fetchall()
        last = runs[-1] if runs else None
        study = next((r for r in runs if r["stage"] == "study" and r["state"] == "completed"), None)
        if study and not any(d == day and stage in ADJUSTABLE for d, stage, _ in entries):
            return None
        if last and last["state"] != "completed":
            attempts = sum(row["stage"] == last["stage"] for row in runs)
            slot = _retry_slot(store, db, last, now, attempts)
        elif last and last["stage"] == "replan":
            return None
        else:
            since = study["started"] if study else ""
            if not _has_evidence(store, db, day, since):
                return None
            stage = "replan" if study else "study"
            slot = (stage, "operator:" + stage)
    if slot and remaining_calls(store, policy, day) > 0:
        return slot
    return None


def _has_evidence(store, db, day, since):
    evidence = db.execute(
        "SELECT 1 FROM objects WHERE kind IN ('source','metric') AND created>? "
        "AND coalesce(json_extract(data,'$.visibility'),'public')='public' "
        "AND json_extract(data,'$.debug_id') IS NULL AND coalesce(json_extract(data,'$.revoked'),0)=0 "
        "AND ((kind='metric' AND json_extract(data,'$.day') BETWEEN ? AND ?) "
        "OR json_extract(data,'$.day')=?) LIMIT 1",
        (
            since,
            (date.fromisoformat(day) - timedelta(days=13)).isoformat(),
            day,
            day,
        ),
    ).fetchone()
    if (
        not evidence
        and db.execute(
            "SELECT 1 FROM directory.sqlite_master WHERE name='inbound_messages'"
        ).fetchone()
    ):
        evidence = db.execute(
            "SELECT 1 FROM directory.inbound_messages WHERE topic=? AND kind IN ('reply','zhihu:reply') "
            "AND created>? AND json_extract(item,'$.content')!='' LIMIT 1",
            (
                store.scope["id"],
                since or (date.fromisoformat(day) - timedelta(days=7)).isoformat(),
            ),
        ).fetchone()
    if not evidence and not since:
        evidence = reviews.count(store, db, day)
    return bool(evidence)


def eligible_tasks(store, db, day):
    changes = history(db, day)
    rows = db.execute(
        "SELECT id,stage,slot,reason,instruction,revision,policy_version,"
        "(SELECT data FROM operator_targets WHERE task_id=t.id) AS target FROM operator_tasks t "
        "WHERE epoch=? AND day=? AND state='ready' AND stage IN (SELECT value FROM json_each(?)) "
        "AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.day=t.day AND r.stage=t.stage AND r.slot=t.slot) "
        "ORDER BY rowid LIMIT 30",
        (store.scope["run_epoch"], day, json.dumps(ADJUSTABLE)),
    )
    current_slots = getattr(store, "planning_slots", None)
    tasks = []
    for row in rows:
        if (
            current_slots is not None
            and (row["stage"], row["slot"]) not in current_slots
        ):
            continue
        if any(change["actor"] == "operator" for change in changes[row["id"]]):
            continue
        task = dict(row)
        task.pop("slot")
        from .operator_plan import OUTPUTS

        task.update(
            topic_id=store.scope["id"],
            business_id=store.scope["business_id"],
            expected_output=OUTPUTS[task["stage"]],
            target=json.loads(task["target"] or "{}"),
        )
        tasks.append(task)
    return tasks


def inputs(store, day):
    from .message_storage import initialize

    initialize(store)
    with store.connection() as db:
        db.execute("BEGIN")
        tasks = eligible_tasks(store, db, day)
        # Only public notification replies are eligible. Keep conversations out of the planner.
        messages = [
            dict(r)
            for r in db.execute(
                """SELECT min(id) AS id,substr(json_extract(item,'$.content'),1,180) AS question,
                   count(DISTINCT coalesce(nullif(json_extract(item,'$.thread_id'),''), id)) AS occurrences
               FROM directory.inbound_messages WHERE topic=? AND kind IN ('reply','zhihu:reply')
               AND json_extract(item,'$.content')!='' AND created>=?
               GROUP BY question ORDER BY occurrences DESC, max(created) DESC LIMIT 12""",
                (
                    store.scope["id"],
                    (date.fromisoformat(day) - timedelta(days=7)).isoformat(),
                ),
            )
        ]
    for message in messages:
        message["question"] = re.sub(
            r"[\w.+-]+@[\w.-]+|(?<!\d)1[3-9]\d{9}(?!\d)",
            "[已隐去联系方式]",
            message["question"],
        )
    metrics = [
        {
            k: r.get(k)
            for k in (
                "id",
                "content_id",
                "account_id",
                "publication_key",
                "window_hours",
                "name",
                "definition",
                "unit",
                "value",
                "day",
                "platform",
            )
        }
        for r in store.objects("metric", limit=100)
        if not r.get("debug_id")
        and r.get("visibility", "public") == "public"
        and (r.get("day") or "") <= day
    ]
    with store.connection() as db:
        due = reviews.items(store, db, day)
    from .operator_experiments import evidence_for_review

    for item in due:
        if "trial_task" in item:
            from .platform_trials import subject_accounts

            item["trial_accounts"] = subject_accounts(store, item)
            item["trial_subjects"] = list(item["trial_accounts"])
        if item.get("experiment"):
            item["comparisons"] = evidence_for_review(store, item, metrics)
    return tasks, messages, metrics, due


def apply(store, day, decisions, tasks, evidence, *, signals=None, expected=None, gaps=None, source_ids=None):
    """Only the exact pending revision shown to the planner may be adjusted."""
    shown = {t["id"]: t["revision"] for t in tasks}
    changed_count = 0
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        from .planning import limits
        from .outcomes import StageSkipped
        from .operator_learning import queue

        current = limits.read(store, db)
        if expected is not None and current != expected:
            raise StageSkipped("经营范围、账号或平台技能已变化，保留原计划")
        if current.stopped:
            return 0
        if gaps:
            queue(store, day, gaps, source_ids or set(), transaction=db)
        from .evaluation.outcomes import evaluate

        # The prompt may be stale. Capture undo data only from rows still eligible
        # under the same write lock that guards task claims and human decisions.
        requested = {task["id"]: task for task in eligible_tasks(store, db, day)
                     if shown.get(task["id"]) == task["revision"]}
        quality = evaluate(store, db, day)
        winners, declined = select(
            decisions, requested, evidence, quality, signals or {}, day
        )
        policy_goal = db.execute("SELECT json_extract(data,'$.goal') FROM settings WHERE id=1").fetchone()[0]
        for proposal, state, alternatives in winners:
            task = requested[proposal.id]
            if question := current.question(proposal, task):
                state = "review"
                proposal.question = " ".join(filter(None, [question, proposal.question]))[:240]
            changed = db.execute(
                "UPDATE operator_tasks SET state=?,instruction=?,reason=?,revision=revision+1,updated=? "
                "WHERE id=? AND revision=? AND state='ready' AND epoch=? AND day=? "
                "AND policy_version=(SELECT version FROM settings WHERE id=1) AND NOT EXISTS "
                "(SELECT 1 FROM runs WHERE day=operator_tasks.day AND stage=operator_tasks.stage AND slot=operator_tasks.slot)",
                (
                    state,
                    proposal.instruction,
                    proposal.reason,
                    now_iso(),
                    proposal.id,
                    task["revision"],
                    store.scope["run_epoch"],
                    day,
                ),
            )
            if not changed.rowcount:
                declined.append("任务已开始或人工决定已更新")
                continue
            changed_count += 1
            from .operator_notices import enqueue

            if state == "review":
                enqueue(
                    store,
                    db,
                    "review",
                    [task["id"], task["revision"] + 1],
                    f"{store.scope['name']} · 有一项运营计划调整需要确认",
                )
            else:
                enqueue(
                    store,
                    db,
                    "replan",
                    [store.scope["id"], day, getattr(store, "daily_slot", None)],
                    f"{store.scope['name']} · 已根据新证据调整计划，查看变动与原因",
                )
            objectives = task["target"].get("objectives", {})
            goal = objectives.get("week") or objectives.get("month") or objectives.get("quarter")
            store.write_event(
                db,
                "operator_plan_change",
                {
                    "task_id": proposal.id,
                    "day": day,
                    "state": state,
                    "previous": "ready",
                    "instruction": proposal.instruction,
                    "previous_instruction": task["instruction"],
                    "previous_reason": task["reason"],
                    "goal": goal or policy_goal,
                    "review_on": alternatives[0]["review_on"],
                    "reconsider_if": proposal.reconsider_if or objectives.get("stop", ""),
                    "counter_evidence": proposal.counter_evidence_ids,
                    "counter_basis": [evidence[k] for k in proposal.counter_evidence_ids],
                    "reason": proposal.reason,
                    "priority": proposal.priority,
                    "question": proposal.question,
                    "evidence": proposal.evidence_ids,
                    "basis": [evidence[key] for key in proposal.evidence_ids],
                    "actor": "agent",
                    "alternatives": alternatives,
                    "mode": proposal.mode,
                    "revision": task["revision"] + 1,
                },
            )
        if declined:
            store.write_event(
                db, "operator_plan_declined", {"day": day, "reasons": declined}
            )
    return changed_count


def retrospective(store, day, due, metrics, result):
    """Attach observations for this topic; operator preferences require an explicit choice."""
    business = store.scope["business_id"]
    findings = {r["id"]: r for r in due}
    measure = {r["id"]: r for r in metrics}
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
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
                "SELECT data FROM resources WHERE business_id=? AND kind=? AND id=?",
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
            from .operator_experiments import comparable_refs

            refs = comparable_refs(prior, refs, measure)
            if prior.get("experiment"):
                row["comparisons"] = prior.get("comparisons", [])
                from .operator_experiments import record_outcome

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
                else "可比指标不足，继续观察",
                metric_ids=refs,
                revision=row["revision"] + 1,
            )
            save(db, business, kind, row)
            if kind == "candidate":
                from .operator_memory import identity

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

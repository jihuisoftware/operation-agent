"""Daily operating cards follow actual scheduler slots and execution receipts."""

import json
import uuid

from .business_run import active
from .operator_decisions import (
    ADJUSTABLE,
    details,
    dispatch_order,
    history,
    update_slot,
)
from .operator_memory import records
from .policy import local_day, now_iso
from . import plan_undo
from .operator_targets import register, presentation
from .operator_digest import share, plan_snapshot, pending_messages


def scheduled(store, policy, now, steps):
    if not store.workspace:
        yield from steps
        return
    from .manual import LABELS
    from .daily_tasks import period

    today = local_day(policy, now)
    version = store.policy()[0]
    entries = list(steps)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(store, db):
            return
        epoch = store.scope["run_epoch"]
        db.execute(
            "UPDATE operator_tasks SET state='expired',revision=revision+1,updated=? "
            "WHERE epoch=? AND state='review' AND day<?",
            (now_iso(), epoch, today),
        )
        if entries or (
            policy["enabled"] and not policy["paused"] and period(policy, now)[1]
        ):
            share(store, db, today)
        for day, stage, slot in entries:
            update_slot(db, epoch, day, stage, slot)
            key = uuid.uuid4().hex
            from .operator_targets import purpose

            reason = purpose(store, db, stage, slot, policy, LABELS.get(stage, stage))
            instruction = ""
            if stage in ("study", "replan") and ":retry:" in slot:
                previous = db.execute(
                    """SELECT t.instruction FROM operator_tasks t
                       JOIN runs r USING(day,stage,slot)
                       WHERE t.epoch=? AND t.day=? AND t.stage=? AND t.policy_version=?
                       AND r.version=? AND r.state='failed' AND t.state='ready'
                       AND t.slot LIKE 'operator:%' ORDER BY r.rowid DESC LIMIT 1""",
                    (epoch, day, stage, version, version),
                ).fetchone()
                if not previous:
                    continue
                instruction = previous["instruction"]
                reason = f"第 {slot.rsplit(':', 1)[1]} 次自动补跑 · {reason}"
            db.execute(
                "INSERT OR IGNORE INTO operator_tasks(id,epoch,day,stage,slot,policy_version,state,reason,instruction,updated) "
                "VALUES (?,?,?,?,?,?,'ready',?,?,?)",
                (key, epoch, day, stage, slot, version, reason, instruction, now_iso()),
            )
            db.execute(
                "UPDATE operator_tasks SET policy_version=?,state=CASE WHEN state='ready' AND instruction!='' THEN 'review' ELSE state END,revision=revision+1,updated=? "
                "WHERE epoch=? AND day=? AND stage=? AND slot=? AND policy_version!=?",
                (version, now_iso(), epoch, day, stage, slot, version),
            )
            row = db.execute(
                "SELECT * FROM operator_tasks WHERE epoch=? AND day=? AND stage=? AND slot=?",
                (epoch, day, stage, slot),
            ).fetchone()
            register(store, db, row, policy)
        if any(stage in ("topics", "content", "trial") for _, stage, _ in entries):
            attach_experiment(store, db, today, epoch)
    # A direct tick may run several stages. Read the revised order after the planner returns.
    if entries and entries[0][1] in ("study", "replan"):
        store.planning_slots = {
            (stage, slot)
            for day, stage, slot in entries
            if day == today and stage in ADJUSTABLE
        }
        yield from dispatch_order(store, entries[:1])
        entries = entries[1:]
    yield from dispatch_order(store, entries)


def approve_claim(store, db, day, stage, slot, version):
    if not store.workspace:
        return True
    if not active(store, db):
        return False
    row = db.execute(
        "SELECT id,state,policy_version,instruction FROM operator_tasks WHERE epoch=? AND day=? AND stage=? AND slot=?",
        (store.scope["run_epoch"], day, stage, slot),
    ).fetchone()
    store.plan_task_id = row["id"] if row else None
    if row:
        from .operator_targets import check_target

        if not check_target(store, db, row, stage):
            return False
        store.plan_instruction = row["instruction"]
        return row["state"] == "ready" and version == row["policy_version"]
    store.plan_instruction = ""
    return True


def revise(store, key, body, *, now=None):
    from datetime import UTC, datetime

    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM operator_tasks WHERE id=?", (key,)).fetchone()
        if (
            not row
            or not active(store, db)
            or row["epoch"] != store.scope["run_epoch"]
            or body.get("epoch", row["epoch"]) != row["epoch"]
        ):
            raise ValueError("计划不属于当前业务轮次")
        current_version, policy = store.policy()
        instant = now or datetime.now(UTC)
        if (
            row["revision"] != body.get("revision")
            or row["day"] != local_day(policy, instant)
            or row["policy_version"] != current_version
        ):
            raise ValueError("计划版本或日期已变化")
        if db.execute(
            "SELECT 1 FROM runs WHERE day=? AND stage=? AND slot=?",
            (row["day"], row["stage"], row["slot"]),
        ).fetchone():
            raise ValueError("任务已开始")
        if body.get("action") == "undo":
            return plan_undo.restore(store, db, row, body, policy, instant)
        state = {
            "approve": "ready",
            "hold": "review",
            "skip": "skipped",
            "edit": "ready",
            "take": "manual",
            "finish": "handled",
        }.get(body.get("action"))
        if not state:
            raise ValueError("请选择有效操作")
        if body.get("action") == "approve" and row["state"] != "review":
            raise ValueError("只有待审核任务可以批准")
        if (body["action"] == "finish") != (row["state"] == "manual"):
            raise ValueError("只可办结人工接手的任务")
        if row["state"] not in ("ready", "review", "manual"):
            raise ValueError("任务已结束")
        if body["action"] == "approve":
            if (
                row["stage"] == "browse"
                and details(history(db, row["day"])[key])["proposed_skip"]
            ):
                state = "skipped"
            plan_undo.check_activation(store, db, row, policy, instant)
        instruction = row["instruction"]
        if body.get("action") == "edit":
            state = row["state"]
            instruction = body["instruction"]
        elif "instruction" in body and body["instruction"] != instruction:
            raise ValueError("请先保存修改后的任务要求，再确认操作")
        if not isinstance(instruction, str) or len(instruction) > 800:
            raise ValueError("任务要求限 800 字")
        db.execute(
            "UPDATE operator_tasks SET state=?,instruction=?,revision=revision+1,updated=? WHERE id=?",
            (state, instruction, now_iso(), key),
        )
        store.write_event(
            db,
            "operator_plan_change",
            {
                "task_id": key,
                "day": row["day"],
                "previous": row["state"],
                "previous_instruction": row["instruction"],
                "action": body["action"],
                "state": state,
                "instruction": instruction,
                "revision": row["revision"] + 1,
                "actor": "operator",
            },
        )
    return {"ok": True}


OUTPUTS = {
    "research": "带来源的资料记录",
    "organize": "整理后的证据",
    "topics": "有依据的候选选题",
    "industry": "行业分析",
    "analytics": "指标解读",
    "content": "待审图文稿",
    "publish": "平台回执",
    "study": "带证据的经营判断",
    "learn": "有出处的案例与试验建议",
    "platform_study": "平台规则、实际内容与用户体验",
    "replan": "根据新反馈调整待办",
    "browse": "公开资料或无发现记录",
    "trial": "试运营样稿",
    "report": "运营日结",
    "dm": "收件与跟进记录",
    "comments": "互动回执",
    "follow": "关注通知处理记录",
}


def display_order(task):
    if task["status"] in ("review", "manual"):
        return 0
    if task["status"] == "running":
        return 1
    if task["status"] == "ready":
        return {"first": 2, "normal": 3, "later": 4}[task["priority"]]
    return 5


def snapshot(directory, business, day=None, *, card_only=False):
    from datetime import UTC, datetime
    from .manual import LABELS
    from .operator_results import activity, artifacts, briefing

    catalog = directory.catalog()
    instant = datetime.now(UTC)
    operating_days = []
    first_topic = None
    followups, planning_limits = [], []
    tasks, reports, stops, drafts = [], [], [], []
    for topic in catalog["topics"]:
        if topic["business_id"] != business:
            continue
        store = directory.store(business, topic["id"])
        version, policy = store.policy()
        date = day or local_day(policy, instant)
        operating_days.append(date)
        if not topic["archived"] and first_topic is None:
            first_topic = topic["id"]
        if not card_only:
            from .platform_trials import drafts as trial_drafts

            drafts.extend(trial_drafts(store, day))
        with store.connection() as db:
            db.execute("BEGIN")
            if not day:
                followups.extend(pending_messages(db, store.scope))
                if not topic["archived"]:
                    from .planning import limits
                    from . import search_schedule
                    notes = limits.read(store, db).summary()
                    notes.extend(search_schedule.notes(store, db, date))
                    if notes:
                        planning_limits.append({"topic_id": topic["id"], "topic": topic["name"], "notes": notes})
            changes = history(db, date)
            results = activity(db, date)
            epoch = catalog["run_epoch"]
            if day or business != catalog["current_business_id"]:
                epoch = db.execute(
                    "SELECT max(epoch) FROM operator_tasks WHERE day=?", (date,)
                ).fetchone()[0]
            for r in db.execute(
                """SELECT t.*,r.id AS run_id,coalesce(r.state,t.state) AS status,r.detail,g.data AS target
                  FROM operator_tasks t LEFT JOIN operator_targets g ON g.task_id=t.id LEFT JOIN runs r ON r.stage=t.stage AND r.slot=t.slot AND r.day=t.day
                  WHERE t.day=? AND t.epoch=? ORDER BY t.rowid""",
                (date, epoch),
            ):
                task = {
                    **dict(r),
                    **details(changes[r["id"]]),
                    "business_id": business,
                    "topic_id": topic["id"],
                    "topic": topic["name"],
                    "expected_output": OUTPUTS.get(r["stage"], "流程产出"),
                    "window": [policy["work_start"], policy["work_end"]],
                    **presentation(r),
                    "date": date,
                    "label": LABELS.get(r["stage"], r["stage"]),
                }
                task["can_undo"] = bool(
                    not day and not store.scope["paused"] and not topic["archived"]
                    and plan_undo.available(task, epoch=catalog["run_epoch"], version=version, now=instant)
                )
                task.pop("target", None)
                artifacts(db, task, *results)
                tasks.append(task)
            reports.extend(
                dict(r, topic_id=topic['id'], topic=topic['name'])
                for r in db.execute(
                    "SELECT id,created,substr(json_extract(data,'$.markdown'),1,1600) AS summary FROM objects WHERE kind='report' AND json_extract(data,'$.day')=?",
                    (date,),
                )
            )
            stops.extend(
                json.loads(r[0])
                for r in db.execute("SELECT data FROM objects WHERE id='business-stop'")
            )
    # The operator sees pending decisions first even when a topic has many earlier routine runs.
    from .business_strategy import context

    strategy = context(store, min(operating_days)) if operating_days else {}
    order = {
        topic["topic_id"]: index
        for index, topic in enumerate(strategy.get("topics", []))
    }
    tasks.sort(
        key=lambda task: (display_order(task), order.get(task["topic_id"], len(order)))
    )
    with directory.connection() as db:
        shared = plan_snapshot(db, business, min(operating_days, default=day))
    if not day:
        shared["planning_limits"] = planning_limits
    shared.update(
        briefing=briefing(tasks, reports),
        followups=followups,
        topic_id=first_topic,
        strategy=strategy,
    )
    if card_only:
        return {
            **shared,
            "tasks": tasks,
            "active": catalog["current_business_id"] == business,
            "reports": reports,
        }
    with directory.connection() as db:
        settings = records(db, business, "operator_setting")
        experiences = [
            row
            for row in records(db, business, "experience")
            if row["status"] != "removed"
        ]
        from .learning.evidence import provenance, conflicts
        from .trial_periods import verified

        today = min(operating_days, default=day or now_iso()[:10])
        disputed = conflicts(experiences, today)
        for row in experiences:
            if row.get("guidance") in ("avoid", "prefer") and not verified(row):
                row.update(guidance="observe", outcome="历史试验待重新验证")
            row.update(
                **provenance(row, today), conflicts=disputed.get(row["id"], [])[:4]
            )
        candidates = records(db, business, "candidate")
        for candidate in candidates:
            if (
                candidate["status"] == "trial"
                and candidate.get("review_on", "9999") <= today
            ):
                candidate["renewable"] = True
        gaps = [r for r in records(db, business, "gap") if r["status"] == "pending"]
        weeks = records(db, business, "weekly")
        weekly = {}
        for w in weeks:
            if not day or w["day"] <= day:
                w.pop("metric_ids", None)
                weekly.setdefault(w["topic_id"], w)

    return {
        **shared,
        "business_id": business,
        "epoch": catalog["run_epoch"],
        "active": catalog["current_business_id"] == business,
        "tasks": tasks,
        "drafts": drafts,
        "reports": reports,
        "stops": stops,
        "experiences": experiences,
        "candidates": candidates,
        "gaps": gaps,
        "weekly": list(weekly.values()),
        "browse": any(s["id"] == "browse" and s["enabled"] for s in settings),
    }


def steps(store, policy, now, base):
    from .daily_tasks import period

    local, opened = period(policy, now)
    entries = list(base)
    if not store.workspace:
        return entries
    day = local.date().isoformat()
    if local.strftime("%H:%M") >= policy["work_end"]:
        with store.connection() as db:
            db.execute(
                "UPDATE operator_tasks SET state='expired',revision=revision+1,updated=? "
                "WHERE epoch=? AND day=? AND stage!='publish' AND state='review'",
                (now_iso(), store.scope["run_epoch"], day),
            )
    if not opened or (policy.get("deadline") and day > policy["deadline"][:10]):
        return scheduled(store, policy, now, entries)
    with store.connection() as db:
        from .plan_reruns import day_owner

        if day_owner(db, day):
            return scheduled(store, policy, now, entries)
    nodes = getattr(store, "workflow_nodes", None)
    stages = (
        {node["id"] for node in nodes} if nodes is not None else set(policy["modules"])
    )
    if policy["modules"]["research"] and "research" in stages:
        with store.workspace.connection() as db:
            browsing = db.execute(
                "SELECT 1 FROM resources WHERE business_id=? AND kind='operator_setting' "
                "AND id='browse' AND json_extract(data,'$.enabled')=1",
                (store.scope["business_id"],),
            ).fetchone()
        if policy["modules"]["industry"] and "industry" in stages:
            from .platform_discovery import research_slot

            slot = research_slot(store, day)
            if slot:
                entries.append(slot)
            else:
                from .operator_learning import choose

                gap = choose(store, policy, day)
                if gap:
                    store.learning_gap = gap
                    entries.append((day, "learn", "operator:learn:" + gap["id"]))
        if browsing:
            entries.append((day, "browse", "operator:browse"))
        from .operator_learning import allocate_reads

        allocate_reads(store, policy, day, entries)
    if policy["modules"]["content"] and "content" in stages:
        entries = allocate_trial(store, policy, day, entries)
    if policy["modules"]["industry"] and "industry" in stages:
        from .operator_planning import planning_slot

        planning = planning_slot(store, policy, day, entries, now)
        if planning:
            entries.insert(0, (day, *planning))
    return scheduled(store, policy, now, entries)


def allocate_trial(store, policy, day, entries):
    from .daily_tasks import manuscripts

    with store.workspace.connection() as db:
        trials = [
            row
            for row in records(db, store.scope["business_id"], "candidate")
            if row["topic_id"] == store.scope["id"] and row["status"] == "trial"
        ]
    drafts = store.objects("platform_draft", day)
    if not trials and not drafts:
        return entries
    completed, _ = manuscripts(store, day)
    remaining = (
        policy["draft_goal"]
        - sum(1 for r in drafts if not r.get("content_id"))
        - len(completed)
    )
    if remaining <= 0:
        return [e for e in entries if e[1] != "content"]
    from .planning.trials import choose

    candidate = choose(store, day, trials)
    if candidate:
        with store.connection() as db:
            locked = db.execute(
                "SELECT 1 FROM operator_tasks t WHERE t.day=? AND epoch=? AND stage='content' "
                "AND (state!='ready' OR instruction!='') AND NOT EXISTS "
                "(SELECT 1 FROM runs r WHERE r.stage=t.stage AND r.day=t.day AND r.slot=t.slot)",
                (day, store.scope["run_epoch"]),
            ).fetchone()
            if locked:
                return entries
            prior = db.execute(
                "SELECT 1 FROM runs WHERE day=? AND stage='trial' AND slot=?",
                (day, "operator:trial:" + candidate["id"]),
            ).fetchone()
            if prior:
                return entries
        if (
            candidate["platform"] == "xiaohongshu"
            or getattr(store, "workflow_nodes", None) is not None
        ) and not any(e[1] == "content" for e in entries):
            return entries
        replacement = (day, "trial", "operator:trial:" + candidate["id"])
        if any(e[1] == "content" for e in entries):
            entries = [replacement if e[1] == "content" else e for e in entries]
        else:
            entries.append(replacement)
    return entries


def attach_experiment(store, db, day, epoch, *, key=None):
    experiment = db.execute(
        "SELECT id,data FROM directory.resources WHERE business_id=? AND kind='experience' "
        "AND json_extract(data,'$.trial_day')=? AND json_extract(data,'$.topic_id')=? "
        "AND json_extract(data,'$.trial_task_id') IS NULL AND json_extract(data,'$.status')='observing' "
        "AND json_type(data,'$.experiment')='object' "
        "AND (? IS NULL OR id=?) ORDER BY created LIMIT 1",
        (store.scope["business_id"], day, store.scope["id"], key, key),
    ).fetchone()
    if not experiment:
        return
    task = db.execute(
        "SELECT id,reason,revision FROM operator_tasks t WHERE day=? AND epoch=? AND state='ready' "
        "AND stage IN ('topics','content','trial') AND NOT EXISTS "
        "(SELECT 1 FROM runs r WHERE r.day=t.day AND r.stage=t.stage AND r.slot=t.slot) "
        "AND NOT EXISTS (SELECT 1 FROM directory.resources x WHERE x.kind='experience' "
        "AND x.business_id=? AND json_extract(x.data,'$.trial_task_id')=t.id) "
        "ORDER BY CASE stage WHEN 'content' THEN 0 WHEN 'trial' THEN 1 ELSE 2 END,rowid LIMIT 1",
        (day, epoch, store.scope["business_id"]),
    ).fetchone()
    if task:
        row = json.loads(experiment["data"])
        db.execute(
            "INSERT OR IGNORE INTO directory.resources SELECT business_id,'experience_version',id||':'||?,data,created "
            "FROM directory.resources WHERE business_id=? AND kind='experience' AND id=?",
            (row["revision"], store.scope["business_id"], row["id"]),
        )
        db.execute(
            "UPDATE directory.resources SET data=json_set(data,'$.trial_task_id',?,'$.revision',?) "
            "WHERE business_id=? AND id=? AND kind='experience'",
            (task["id"], row["revision"] + 1, store.scope["business_id"], row["id"]),
        )
        reason = "验证运营经验：" + row["statement"]
        db.execute(
            "UPDATE operator_tasks SET reason=?,revision=revision+1,updated=? WHERE id=?",
            (reason, now_iso(), task["id"]),
        )
        store.write_event(
            db,
            "operator_plan_change",
            {
                "task_id": task["id"],
                "day": day,
                "actor": "operator",
                "action": "trial",
                "previous_reason": task["reason"],
                "reason": reason,
                "state": "ready",
                "revision": task["revision"] + 1,
            },
        )


def publication_slots(store, policy, now, releases):
    """Keep one decision for a reviewed revision even if it becomes overdue overnight."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(policy["timezone"])
    by_slot = {}
    for release in releases:
        at = datetime.fromisoformat(release["publish_at"])
        day = at.astimezone(zone).date().isoformat()
        if day <= local_day(policy, now):
            slot = f"content-release:{release['content_id']}:{release['revision']}"
            by_slot[(day, "publish", slot)] = release
    return [(key, by_slot[key]) for key in scheduled(store, policy, now, by_slot)]

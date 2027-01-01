"""Daily work is claimed through the existing topic run ledger, independently of the minute it starts."""

from datetime import datetime, timedelta, UTC
import hashlib
import json
import re
from zoneinfo import ZoneInfo

from .policy import local_day
from .topics import catalog_snapshot, writing_choice

INTERNAL = ("research", "peer_study", "organize", "analytics", "industry", "topics", "content")
INBOX = {"dm": "dm", "follow": "follow"}


def valid_clock(value):
    return isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is not None


def validate(policy):
    if (
        not all(valid_clock(policy[key]) for key in ("work_start", "work_end"))
        or policy["work_start"] >= policy["work_end"]
    ):
        raise ValueError("运营时段需在同一天内，结束时间应晚于开始时间")
    for key, label, maximum in [
        ("draft_goal", "每日新稿目标", 100),
        ("inbox_interval", "收件间隔（分钟）", 1440),
    ]:
        if type(policy[key]) is not int or not 1 <= policy[key] <= maximum:
            raise ValueError(f"{label}应为 1 至 {maximum} 的整数")


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]


def record_draft(store, db, row):
    if (
        getattr(store, "debug_id", None)
        or not (row.get("production_input") or row.get("manual"))
        or row.get("state") not in ("pending_review", "needs_review")
        or (row.get("review_pending") and (row.get("automatic_review") or {}).get("approved") is None)
    ):
        return
    root = row.get("revision_root_id") or row["id"]
    lineage = db.execute(
        "SELECT json_extract(data,'$.debug_id'),json_extract(data,'$.draft_mode') FROM objects WHERE id=?",
        (root,),
    ).fetchone()
    if not lineage or lineage[0] or lineage[1] == "new_variant":
        return
    from .policy import now_iso

    key = "daily-draft:" + root
    data = {
        "day": row["day"],
        "root": root,
        "topic": (row.get("selected_topic") or {}).get("title") or row["title"],
    }
    db.execute(
        "INSERT OR IGNORE INTO objects VALUES (?, 'daily_draft', ?, ?)", (key, json.dumps(data), now_iso())
    )


def manuscripts(store, day):
    # Root versions count once, even if a child later needs a new cover or is published.
    with store.connection() as db:
        rows = db.execute(
            """SELECT id,json_extract(data,'$.revision_root_id') AS root,json_extract(data,'$.selected_topic.title') AS topic,
            json_extract(data,'$.title') AS title,json_extract(data,'$.ready') AS ready,json_extract(data,'$.state') AS state,
            json_extract(data,'$.review_pending') AS pending,
            json_extract(data,'$.automatic_review.approved') IS NOT NULL AS decided
            FROM objects WHERE kind='content' AND json_extract(data,'$.day')=?
            AND (json_extract(data,'$.production_input') IS NOT NULL OR json_extract(data,'$.manual')=1) AND json_extract(data,'$.debug_id') IS NULL
            AND coalesce(json_extract(data,'$.draft_mode'),'reuse')!='new_variant'
            AND NOT EXISTS(SELECT 1 FROM objects root WHERE root.id=json_extract(objects.data,'$.revision_root_id')
                AND (json_extract(root.data,'$.debug_id') IS NOT NULL OR json_extract(root.data,'$.draft_mode')='new_variant'))""",
            (day,),
        ).fetchall()
    # Historical runs also saved a negative decision on review errors. Without
    # a decision, an interrupted check must still be able to resume its draft.
    used = {
        (row["topic"] or row["title"]).strip().casefold() for row in rows
        if row["decided"] or (not row["pending"] and row["state"] != "needs_material")
    }
    completed = {
        row["root"] or row["id"]
        for row in rows
        if row["ready"] or (row["state"] in ("needs_review", "pending_review") and (row["decided"] or not row["pending"]))
    }
    with store.connection() as db:
        # Declining a draft must not immediately trigger an automatic rewrite of the same topic.
        for title, in db.execute("""SELECT coalesce(json_extract(data,'$.selected_topic.title'),json_extract(data,'$.title'))
                                   FROM objects WHERE kind='declined_content' AND json_extract(data,'$.day')=?""", (day,)):
            used.add(title.strip().casefold())
        for row in db.execute(
            "SELECT json_extract(data,'$.root'),json_extract(data,'$.topic') FROM objects WHERE kind='daily_draft' AND json_extract(data,'$.day')=?",
            (day,),
        ):
            completed.add(row[0])
            used.add(row[1].strip().casefold())
    return completed, used


def manuscript_links(store, day, roots):
    if not roots:
        return []
    with store.connection() as db:
        rows = db.execute("""SELECT coalesce(json_extract(data,'$.revision_root_id'),id) AS root, id,
            json_extract(data,'$.title') AS title FROM objects WHERE kind='content'
            AND root IN (SELECT value FROM json_each(?)) AND json_extract(data,'$.debug_id') IS NULL
            AND coalesce(json_extract(data,'$.draft_mode'),'reuse')!='new_variant' ORDER BY rowid DESC""",
            (json.dumps(sorted(roots)),))
        by_root = {}
        for root, identity, title in rows:
            by_root.setdefault(root, {'root_id': root, 'content_id': identity, 'title': title})
        for root, title in db.execute("""SELECT json_extract(data,'$.root'),json_extract(data,'$.topic')
                FROM objects WHERE kind='daily_draft' AND json_extract(data,'$.day')=?""", (day,)):
            if root in roots:
                by_root.setdefault(root, {'root_id': root, 'content_id': None, 'title': title})
    return [by_root.get(root, {'root_id': root, 'content_id': None, 'title': '历史稿件'}) for root in sorted(roots)]


def choose_topic(store, policy, day):
    _, used = manuscripts(store, day)
    return writing_choice(store, policy, day, *catalog_snapshot(store, policy, day), used)


def writing_demand(store, policy, day):
    completed, used = manuscripts(store, day)
    missing = max(0, policy["draft_goal"] - len(completed))
    topic = writing_choice(store, policy, day, *catalog_snapshot(store, policy, day), used) if missing else None
    return missing, used, topic


def material_state(store, day, policy):
    with store.connection() as db:
        rows = db.execute(
            """SELECT kind,id,json_extract(data,'$.text_revision'),json_extract(data,'$.fingerprint'),
            json_extract(data,'$.authorized'),json_extract(data,'$.revoked'),json_extract(data,'$.enabled')
            FROM objects WHERE kind IN ('source','organized_source','analytics_report','industry_report','task','asset','source_pin','peer_insight')
            AND (json_extract(data,'$.scope_topic') IS NULL OR json_extract(data,'$.scope_topic') COLLATE ops_topic=?)
            AND (kind!='asset' OR (coalesce(json_extract(data,'$.generated_typography'),0)=0
            AND coalesce(json_extract(data,'$.generated_magazine'),0)=0 AND coalesce(json_extract(data,'$.designer_cover'),0)=0
            AND coalesce(json_extract(data,'$.designer_background'),0)=0 AND coalesce(json_extract(data,'$.generated_visual_art'),0)=0))
            ORDER BY kind,id""",
            (policy["topic"],),
        )
        groups = {}
        for row in rows:
            groups.setdefault(row[0], []).append(tuple(row[1:]))
        return {key: signature(values) for key, values in groups.items()}


def internal_slots(store, policy, day):
    state = material_state(store, day, policy)
    deps = {
        "research": (),
        "peer_study": (),
        "organize": ("source", "source_pin", "organized_source"),
        "analytics": ("organized_source",),
        "industry": ("analytics_report",),
    }
    for stage, inputs in deps.items():
        if policy["modules"][stage]:
            yield stage, "daily:" + signature([state.get(key) for key in inputs])
    writing = policy["modules"]["content"]
    from .creative_profile import read as creative_strategy
    strategy = creative_strategy(store, policy) if writing or policy["modules"]["topics"] else None
    if writing:
        missing, used, topic = writing_demand(store, policy, day)
        if not missing:
            return
    if policy["modules"]["topics"] and (not writing or not topic):
        inputs = [state.get("organized_source"), state.get("industry_report")]
        if policy["modules"].get("peer_study"):
            inputs.append(state.get("peer_insight"))
        if strategy:
            inputs.extend([strategy["stamp"], state.get("asset")])
        if writing:
            # A new claim requires changed evidence, a changed goal or real writing progress.
            inputs.extend([missing, sorted(used)])
        yield "topics", "daily:" + signature(inputs)
        return
    if not writing or (not topic and used):
        return
    inputs = [topic, state.get("organized_source"), state.get("asset"), state.get("task")]
    if policy["modules"].get("peer_study"):
        inputs.append(state.get("peer_insight"))
    yield "content", "daily:" + signature(inputs)


def period(policy, now):
    local = now.astimezone(ZoneInfo(policy["timezone"]))
    clock = local.strftime("%H:%M")
    return local, policy["work_start"] <= clock < policy["work_end"]


def remember_day(store, day, policy):
    from .collection_ledger import load, save

    key = "daily-plan:" + day
    previous = load(store, key)
    state = {"day": day, "goal": policy["draft_goal"], "end": policy["work_end"],
             "report_enabled": policy["modules"]["report"]}
    if not previous or any(previous.get(k) != v for k, v in state.items()):
        save(store, "daily_plan", key, state)


def candidates(store, policy, now):
    local, open_now = period(policy, now)
    day = local.date().isoformat()
    if policy["modules"]["report"]:
        from .daily_close import next_slot

        report = next_slot(store, policy, local)
        if report:
            yield report
    if not open_now or (policy["deadline"] and day > policy["deadline"][:10]):
        return
    start = datetime.fromisoformat(day + "T" + policy["work_start"]).replace(tzinfo=local.tzinfo)
    bucket = int((local - start).total_seconds() // (60 * policy["inbox_interval"]))
    slot = "poll:" + (start + timedelta(minutes=bucket * policy["inbox_interval"])).strftime("%H:%M")
    from .message_intake import scan_enabled

    inbox = [
        stage
        for stage, kind in INBOX.items()
        if policy["modules"][stage] and (stage == "dm" or scan_enabled(store, policy, kind))
    ]
    with store.connection() as db:
        last = dict(
            db.execute(
                "SELECT stage,max(rowid) FROM runs WHERE day=? AND slot LIKE 'poll:%' GROUP BY stage", (day,)
            )
        )
        internal_last = db.execute(
            "SELECT coalesce(max(rowid),0) FROM runs WHERE day=? AND slot LIKE 'daily:%' AND stage NOT IN ('comments','report')",
            (day,),
        ).fetchone()[0]
    work = list(internal_slots(store, policy, day))
    polls = [(stage, slot) for stage in sorted(inbox, key=lambda stage: last.get(stage, 0))]
    # Alternate between production and inbox work when both remain eligible.
    ordered = polls + work if internal_last > max(last.values(), default=0) else work + polls
    if policy["modules"]["comments"] and policy["allowed"]["comment"]:
        # Check the current notification window before the daily outreach. With
        # both modules enabled the next tick still claims only one outstanding slot.
        ordered = polls + [("comments", "daily:outreach")] + work if not last else [("comments", "daily:outreach")] + ordered
    for stage, slot in ordered:
        yield day, stage, slot


def slot_states(store, policy, now, retry):
    """Describe the current slots, using the same claims for dispatch and the Today view."""
    from .collection_ledger import load

    current_day = local_day(policy, now)
    from .model_auth import released_run
    from .upstream_retry import requested
    from .peer_study import quota_restored
    version = store.policy()[0]
    seeded = (load(store, "daily-seed:" + current_day) or {}).get("steps", {})
    intent = (load(store, "daily-continue:" + current_day) or {}) if retry else {}
    targets = intent.get("retry_targets") if intent.get("request") == retry else None
    with store.connection() as db:
        from .plan_reruns import day_owner
        held = day_owner(db, current_day)
        for day, stage, slot in candidates(store, policy, now):
            if day == current_day and held:
                continue
            if day == current_day and slot == seeded.get(stage):
                continue
            prior = db.execute(
                "SELECT id,state,slot,detail,version FROM runs WHERE day=? AND stage=? AND slot=?", (day, stage, slot)
            ).fetchone()
            if not prior:
                yield day, stage, slot, "ready", ""
                continue
            if stage not in INTERNAL:
                continue
            attempts = db.execute(
                "SELECT id,state,slot,detail,version FROM runs WHERE day=? AND stage=? AND slot GLOB ? ORDER BY rowid",
                (day, stage, slot + ":retry:*"),
            ).fetchall()
            last = attempts[-1] if attempts else prior
            if stage == "peer_study" and quota_restored(db, day, policy, last):
                yield day, stage, slot + ":retry:" + last["id"], "ready", "读取额度已恢复，等待补跑运营研究"
            elif last["state"] == "interrupted":
                yield day, stage, slot + f":retry:{len(attempts) + 1}", "ready", last["detail"]
            elif last["state"] in ("failed","needs_attention") and last["version"] == version and released_run(store,db,last["id"]):
                yield day, stage, slot + ":retry:" + last["id"], "ready", last["detail"]
            elif last["state"] == "failed":
                if stage == "organize" and requested(db, day, version, slot, last['id']):
                    yield day, stage, slot + ":retry:" + last['id'], "ready", last["detail"]
                elif (retry and (targets is None or last["id"] in targets)
                      and not any(row["slot"].endswith(":" + retry) for row in attempts)):
                    yield day, stage, slot + ":retry:" + retry, "ready", last["detail"]
                else:
                    yield day, stage, slot, "failed", last["detail"]
            elif last["state"] == "running":
                yield day, stage, last["slot"], "running", last["detail"]


def available(store, policy, now):
    for day, stage, slot, state, _ in slot_states(store, policy, now, getattr(store, "daily_continue", None)):
        if state == "ready":
            yield day, stage, slot


def usage(store, day, policy, now=None):
    from .collection_ledger import budget
    from .model_budget_ledger import totals
    from .model_budget_settings import effective_topic_limit, profile_config

    with store.connection() as db:
        tokens = totals(store, db, day)["tokens"]
        limit = effective_topic_limit(db, policy)
        shared = {}
        if store.workspace:
            limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
            shared_day = local_day({"timezone": limits.get("_timezone", "Asia/Shanghai")}, now)
            shared = {"shared_model": totals(store, db, shared_day, profile=True)["tokens"],
                      "shared_limit": profile_config(limits)["tokens"]}
    return {
        "source": budget(store, day),
        "source_limit": policy["limits"]["source"],
        "model": tokens,
        "model_limit": limit,
        "unit": "Token",
        **shared,
    }


def next_poll(policy, day, now, open_now):
    if not any(policy["modules"][stage] for stage in INBOX):
        return None
    local = now.astimezone(ZoneInfo(policy["timezone"]))
    start = datetime.fromisoformat(day + "T" + policy["work_start"]).replace(tzinfo=local.tzinfo)
    minutes = (local - start).total_seconds() // 60
    following = start + timedelta(
        minutes=(minutes // policy["inbox_interval"] + 1) * policy["inbox_interval"]
    )
    if local < start:
        following = start
    elif (
        not open_now or following.date() != local.date() or following.strftime("%H:%M") >= policy["work_end"]
    ):
        following = start + timedelta(days=1)
    return following.isoformat()


def window_state(store, policy, local, open_now):
    scope = store.workspace.resolve(store.scope['business_id'], store.scope['id']) if store.workspace else {}
    archived = bool(scope.get('archived') or scope.get('business_archived'))
    enabled = policy['enabled'] and not (policy['paused'] or archived or scope.get('paused'))
    next_window = None
    if enabled and not open_now:
        date = local.date()
        if local.strftime('%H:%M') >= policy['work_end']:
            date += timedelta(days=1)
        if not policy['deadline'] or date.isoformat() <= policy['deadline'][:10]:
            start = datetime.fromisoformat(date.isoformat() + 'T' + policy['work_start']).replace(tzinfo=local.tzinfo)
            next_window = start.astimezone(UTC).astimezone(local.tzinfo).isoformat()
    return {'enabled': enabled, 'archived': archived, 'business_paused': bool(scope.get('paused')),
            'timezone': policy['timezone'], 'next_window_at': next_window}


def today(store, now=None):
    now = now or datetime.now(UTC)
    version, policy = store.policy()
    day = local_day(policy, now)
    local, open_now = period(policy, now)
    done, used = manuscripts(store, day)
    with store.connection() as db:
        from .topic_summary import current_blocker
        blocker = current_blocker(store, db, policy, now)
        runs = [
            dict(r)
            for r in db.execute(
                """SELECT stage,slot,state,detail FROM runs WHERE day=?
            AND (slot LIKE 'daily:%' OR slot LIKE 'poll:%' OR stage='content_repair') ORDER BY rowid DESC LIMIT 60""",
                (day,),
            )
        ]
        queue = [
            json.loads(r[0])
            for r in db.execute("""SELECT data FROM objects WHERE kind='content_release'
            AND json_extract(data,'$.state') IN ('scheduled','waiting_slot') ORDER BY created LIMIT 50""")
        ]
    from .readiness import conditions

    setup = conditions(store, policy)
    reasons = {stage: list(row["reasons"]) for stage, row in setup.items() if row["selected"] and row["reasons"]}
    if setup["organize"]["waiting_upstream"] and policy["modules"]["organize"]:
        reasons.setdefault("organize", []).append("等待采集来源")
    if setup["content"]["waiting_upstream"] and policy["modules"]["content"]:
        peer_only = policy["modules"].get("peer_study") and not policy["modules"]["research"]
        reasons.setdefault("content", []).append("等待今日运营研究结果" if peer_only else "等待可用的整理资料")
    from .collection_ledger import load
    from .daily_guidance import guidance, model_limit_reason

    intent = load(store, "daily-continue:" + day) or {}
    retry = intent.get("request") if intent.get("version") == version else None
    slots = list(slot_states(store, policy, now, retry))
    waiting_topic = (
        policy["modules"]["content"]
        and (policy["modules"]["topics"] or used)
        and len(done) < policy["draft_goal"]
        and not choose_topic(store, policy, day)
    )
    allowance = usage(store, day, policy, now)
    budget_reason = model_limit_reason(allowance)
    if budget_reason:
        for _, stage, _, state, _ in slots:
            if state == "ready" and budget_reason not in reasons.get(stage, []):
                reasons.setdefault(stage, []).append(budget_reason)
    if allowance["source"] >= allowance["source_limit"] and policy["modules"]["research"]:
        reasons.setdefault("research", []).append("已达到每日采集上限")
    if allowance["source"] >= allowance["source_limit"] and policy["modules"]["peer_study"]:
        reasons.setdefault("peer_study", []).append("已达到每日来源读取上限")
    online = store.online()
    can_run = any(state == "ready" and stage not in reasons and (stage not in (*INBOX, "comments", "publish", "peer_study") or online)
                  for _, stage, _, state, _ in slots)
    daily = {
        **window_state(store, policy, local, open_now),
        'manuscripts': manuscript_links(store, day, done),
        "version": version,
        "day": day,
        "topic": policy["topic"],
        "goal": policy["draft_goal"],
        "completed": len(done),
        "next_poll": next_poll(policy, day, now, open_now),
        "usage": allowance,
        "window": [policy["work_start"], policy["work_end"]],
        "can_run": can_run,
        "scope": {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]} if store.scope else None,
        "open": open_now,
        "waiting_topic": bool(waiting_topic),
        "reasons": reasons,
        "runs": runs,
        "queue": [
            {
                "content_id": r["content_id"],
                "publish_at": r.get("publish_at"),
                "detail": r.get("detail"),
                "state": r["state"],
            }
            for r in queue
        ],
    }
    from .upstream_retry import target
    daily["upstream_retry"] = target(store, policy, day, slots) if open_now and daily["enabled"] else None
    daily["blocker"] = blocker
    daily["guidance"] = guidance(daily, policy, slots, setup, budget_reason)
    return daily

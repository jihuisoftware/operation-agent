"""Link one-off trials to the actual manuscripts and comparable observations."""

from datetime import date, timedelta
import json

from .metric_basis import Readings, basis, comparable_sample, numeric
from .trial_periods import advice, period, verified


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


def _subjects(store, row):
    from .trial_application import reviewable
    from .trial_attribution import issues

    task = row.get("trial_task_id")
    with store.connection() as db:
        db.execute("BEGIN")
        if not reviewable(db, store.scope, row):
            return None
        outputs = db.execute(
            """SELECT c.id,c.kind,json_extract(c.data,'$.platform') AS platform,
                      json_extract(c.data,'$.content_id') AS original,
                      json_extract(c.data,'$.account') AS author,p.data AS receipt
               FROM objects c JOIN runs r ON r.id=json_extract(c.data,'$.run_id')
               JOIN operator_tasks t ON t.slot=r.slot AND t.day=r.day AND t.stage=r.stage
               LEFT JOIN objects p ON p.id='receipt:'||c.id AND p.kind='platform_receipt'
               WHERE t.id=? AND c.kind IN ('content','platform_draft')""",
            (task,),
        ).fetchall()
        subjects = {r["id"] for r in outputs}
        subjects.update(
            r[0]
            for r in db.execute(
                """SELECT c.id FROM objects c JOIN objects b ON b.id=json_extract(c.data,'$.selected_topic.brief_id')
               JOIN runs r ON r.id=json_extract(b.data,'$.run_id') JOIN operator_tasks t ON t.day=r.day
               AND t.slot=r.slot AND t.stage=r.stage WHERE t.id=? AND c.kind='content' AND b.kind='brief'""",
                (task,),
            )
        )

    authors = {}
    for item in outputs:
        if item["kind"] == "platform_draft":
            receipt = json.loads(item["receipt"] or "{}")
            author = receipt.get("account_id") if item["author"] == "人工发布" else item["author"]
            if issues(receipt.get("web_check", {})) or receipt.get("account_id", author) != author:
                author = None
            post = None if item["original"] else receipt.get("publication_key")
            authors[item["id"]] = (item["platform"], author, post, receipt.get("day", ""))
    return subjects, authors


def _same_publication(actual, key, observation):
    if not actual:
        return True
    platform, author, post, day = actual
    return (key.platform == platform and key.account_id == author and observation["day"] >= day
            and (not post or observation.get("publication_key") == post))


def evidence_for_review(store, row, metrics):
    from .learning.account_scope import owner

    trial = row.get("experiment")
    if not trial:
        return [], ""
    selected = _subjects(store, row)
    if selected is None:
        return [], "尚未确认公开作品实际采用本次改动，暂不计入试验"
    subjects, authors = selected
    # A general hypothesis has no platform until its first observation.
    # Continue that series on the original platform without changing the
    # user's saved preference or using the account currently signed in.
    previous = row.get("observations") or []
    platform = row["platform"] or (previous[-1].get("platform") if previous else "")
    account = owner({**row, "platform": platform})
    groups = {}
    since = previous[-1]["day"] if previous else ""
    for observation in sorted(metrics, key=lambda r: r.get("day") or "", reverse=True):
        observed = observation.get("day") or ""
        if observed <= since or observed < trial["start"]:
            continue
        key = basis(observation)
        if not key or key.name != trial["metric"] or (platform and key.platform != platform):
            continue
        if account is not None and account != key.account_id:
            continue
        if not _same_publication(authors.get(observation["content_id"]), key, observation):
            continue
        if trial["control"] and observation["content_id"] not in subjects | {trial["control"]}:
            continue
        groups.setdefault(key, Readings()).add(observation)

    comparisons = []
    note = ""
    for key, readings in groups.items():
        valid = readings.valid
        observed = [r["id"] for k, r in valid.items() if k in subjects]
        controls = [r["id"] for k, r in valid.items() if k not in subjects]
        if observed and controls:
            window = period(valid.values(), row.get("observations"), key.window_hours, trial["start"])
            if window.note:
                note = window.note
                continue
            comparisons.append({
                **key._asdict(),
                "sample_size": len(observed) + len(controls),
                "missing": readings.missing,
                "observed": observed,
                "controls": controls,
            })
    return comparisons, "" if comparisons else note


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
        return _platform_refs(prior, refs, measure)
    return refs


def _platform_refs(prior, refs, measure):
    selected = Readings()
    keys = set()
    for identity in dict.fromkeys(refs):
        row = measure[identity]
        content = row.get("content_id")
        key = basis(row)
        if (not key or content not in prior.get("trial_subjects", []) or key.platform != prior["platform"]
                or key.account_id != prior.get("trial_accounts", {}).get(content)
                or not numeric(row.get("value")) or (row.get("day") or "") < prior.get("started", "")[:10]):
            return []
        keys.add(key)
        selected.add(row)
    if len(keys) != 1 or len(selected.valid) != len(set(refs)):
        return []
    return [r["id"] for r in selected.valid.values()]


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


def weekly(store, db, day, metrics, proposal):
    """One grounded business recommendation per topic and ISO week."""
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
    if any(not basis(material[k]) for k in refs):
        return
    fields = ("judgment", "next_action", "reconsider_if")
    if not all(
        isinstance(proposal.get(k), str) and proposal[k].strip() for k in fields
    ):
        return
    week = date.fromisoformat(day).isocalendar()[:2]
    business = store.scope["business_id"]
    key = identity("weekly", week, store.scope["id"])
    citations = list(dict.fromkeys(refs))
    if db.execute(
        "SELECT 1 FROM directory.resources WHERE business_id=? AND kind='weekly' AND id=?",
        (business, key),
    ).fetchone():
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
            "metric_ids": citations,
            "evidence": [{field: value for field, value in material[k].items() if field != "publication_key"}
                         for k in citations[:6]],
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
                f"{s['dimension']} · {s['platform']} {s.get('account_id', '')} · {s['name']}（{s['definition']}，"
                f"观察 {s['window_hours']} 小时）近七日篇均 {s['value']}{s['unit']}，"
                f"样本 {s['samples'][1]} 篇，缺失 {s['missing'][1]} 篇"
                for s in topic["signals"] if s.get("window_hours") and s.get("value") is not None
            )
    for item in decisions:
        if item.get("withdrawn_at"):
            lines.append("本周经营判断已由用户撤回，后续不再沿用")
            continue
        if item.get("superseded"):
            lines.append("本周判断的指标已更新，原建议已停用")
            continue
        lines.extend(
            [
                f"本周判断　{item['judgment']}",
                f"下一步　{item['next_action']}",
                f"调整条件　{item['reconsider_if']}",
            ]
        )
    for item in observations[:6]:
        changed = any(s.get("superseded") for s in item.get("observations", [])[-2:])
        conclusion = "指标已更新，待重新验证" if changed else item["conclusion"]
        lines.append(f"复盘　{item['statement']} · {conclusion}")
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
        window = comparable_sample(comparison, measures, trial, previous, day)
        if not window or window.note:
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
                "sample_times": window.times,
                "window_hours": comparison["window_hours"],
                "samples": [len(comparison["observed"]), len(comparison["controls"])],
                "missing": comparison.get("missing", 0),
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
        row["guidance"] = advice(previous, trial)
        return sample_ids
    return []


def lessons(store, day, *, platform=""):
    """Only apply trial findings to later planning; approvals and durable preferences stay human-owned."""
    if not store.workspace:
        return []
    with store.connection() as db:
        db.execute("BEGIN")
        if platform:
            from .learning.account_scope import current

            account = current(db, store.scope, platform)
            return [trial for _, trial in account_trials(db, store.scope, day, platform, account)]
        return trial_inputs(verified_trials(db, store.scope, day))


def verified_trials(db, scope, day, *, platform="", account=""):
    from itertools import islice
    from .trial_application import reviewable

    candidates = (
        json.loads(r[0])
        for r in db.execute(
            """SELECT data FROM resources
              WHERE business_id=? AND kind='experience' AND json_extract(data,'$.topic_id')=?
              AND json_extract(data,'$.status') IN ('observing','adopted')
              AND coalesce(json_extract(data,'$.unverified_metric'),0)=0
              AND json_extract(data,'$.guidance') IN ('prefer','avoid')
              AND json_extract(data,'$.last_review')<? AND coalesce(nullif(json_extract(data,'$.valid_until'),''),?)>=?
              ORDER BY created DESC""",
            (scope["business_id"], scope["id"], day, day, day),
        )
    )
    eligible = filter(verified, candidates)
    if platform:
        eligible = (row for row in eligible if all(o.get("platform") == platform and o.get("account_id") == account
                                                  for o in row["observations"][-2:]))
    return list(islice((row for row in eligible if reviewable(db, scope, row)), 6))


def account_trials(db, scope, day, platform, account):
    """Keep checked revisions local while projecting only the two comparable readings."""
    if not platform or not account:
        return []
    rows = verified_trials(db, scope, day, platform=platform, account=account)
    return [(row["revision"], trial) for row, trial in zip(rows, trial_inputs(rows), strict=True)]


def trial_inputs(rows):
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

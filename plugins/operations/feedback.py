"""Evidence-bound next-day suggestions; never edits standing authorization."""

from collections import defaultdict
import json

from .metric_basis import Readings, basis


def samples(db, day, *, scope=None, only=None):
    from .run_scope import belongs
    from .trial_attribution import ELIGIBLE

    narrowed = """AND json_extract(data,'$.platform')=? AND json_extract(data,'$.account_id')=?
                  AND json_extract(data,'$.name')=?""" if only else ""
    params = (day, only.platform, only.account_id, only.name) if only else (day,)
    for identity, raw in db.execute(f"""SELECT id,data FROM objects WHERE kind='metric'
            AND json_extract(data,'$.day')=? {narrowed} AND {ELIGIBLE} ORDER BY created DESC,rowid DESC""", params):
        metric = {**json.loads(raw), "id": identity}
        if scope and not belongs(metric, scope.batch, scope.run_ids):
            continue
        key = basis(metric)
        if key and (only is None or only == key):
            yield key, metric


def readings(db, day, *, scope=None, only=None):
    groups = defaultdict(Readings)
    for key, metric in samples(db, day, scope=scope, only=only):
        groups[key].add(metric)
    return groups


def comparisons(db, groups):
    from .learning.observations import FIELDS

    suggestions = []
    for key, readings in groups.items():
        metrics = readings.valid
        if len(metrics) < 2:
            continue
        ranked = sorted(metrics.values(), key=lambda m: m["value"], reverse=True)
        evidence = [{k: row.get(k) for k in FIELDS} for row in ranked]
        suggestions.append(
            {
                **key._asdict(),
                "sample_size": len(metrics),
                "missing": readings.missing,
                "evidence": evidence,
                "metric_ids": [m["id"] for m in ranked],
                "content_id": ranked[0]["content_id"],
                "caveat": "观察数据不代表因果，不调整权限或额度",
            }
        )
    if suggestions:
        ids = list({e["content_id"] for item in suggestions for e in item["evidence"]})
        titles = dict(
            db.execute(
                "SELECT id,json_extract(data,'$.title') FROM objects WHERE kind='content' "
                "AND id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        )
        for item in suggestions:
            for evidence in item["evidence"]:
                evidence["title"] = titles.get(evidence["content_id"])
                evidence["source"] = str(evidence.get("source") or "未记录来源")
            top = item["evidence"][0]
            rank = (
                "并列最高"
                if top["value"] == item["evidence"][1]["value"]
                else "排在首位"
            )
            item["text"] = (
                f"按{item['name']}（{item['definition']}）比较，"
                f"「{top['title'] or top['content_id']}」为 {top['value']}{item['unit']}，{rank}。"
            )
    return suggestions


def review(store, day, *, scope=None):
    from .business_run import active
    from .learning import daily_comparisons
    from .learning.observations import backfill

    backfill(store)
    with store.connection() as db:
        # Save the observation against the exact snapshot used to compare
        # readings. A concurrent correction must either precede or retire it.
        db.execute("BEGIN IMMEDIATE" if store.workspace else "BEGIN")
        groups = readings(db, day, scope=scope)
        suggestions = comparisons(db, groups)
        if suggestions and store.workspace and active(store, db) and not getattr(store, "debug_id", None):
            complete = readings(db, day) if scope and scope.batch else groups
            daily_comparisons.remember(store, db, day, suggestions, groups, complete)
    conflicts = sum(group.conflicts for group in groups.values())
    result = {
        "day": day,
        "conflicts": conflicts,
        "suggestions": suggestions,
        "reason": "同口径有数值的内容指标排序"
        if suggestions
        else "需至少两篇不同作品的有效读数，请核对平台、账号、指标口径、单位和观察时长",
    }
    if conflicts:
        result["reason"] += f"。有 {conflicts} 组同一时刻的读数冲突，已排除，请核对后补充新的采样"
    store.put(
        "review",
        result,
        f"review:{day}" + (f":manual:{scope.batch}" if scope and scope.batch else ""),
    )
    return result

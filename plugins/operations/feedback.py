"""Evidence-bound next-day suggestions; never edits standing authorization."""

from collections import defaultdict
import json


def review(store, day, *, scope=None):
    from .learning.observations import backfill, FIELDS

    backfill(store)
    groups = defaultdict(dict)
    for metric in scope.objects("metric") if scope else store.objects("metric", day):
        if metric.get("debug_id") or metric.get("visibility", "public") != "public":
            continue
        if type(metric.get("value")) not in {int, float}:
            continue
        if not all(
            isinstance(metric.get(k), str) and metric[k].strip()
            for k in ("name", "definition", "content_id")
        ):
            continue
        # Objects arrive newest first. Compare the latest observation of each manuscript.
        key = (
            metric["name"],
            metric["definition"],
            str(metric.get("unit") or ""),
            str(metric.get("platform") or ""),
            str(metric.get("account_id") or ""),
        )
        groups[key].setdefault(metric["content_id"], metric)
    suggestions = []
    for (name, definition, unit, platform, account), metrics in groups.items():
        if len(metrics) < 2:
            continue
        ranked = sorted(metrics.values(), key=lambda m: m["value"], reverse=True)
        evidence = [{k: row.get(k) for k in FIELDS} for row in ranked]
        suggestions.append(
            {
                "account_id": account,
                "name": name,
                "definition": definition,
                "unit": unit,
                "platform": platform,
                "evidence": evidence,
                "metric_ids": [m["id"] for m in ranked],
                "content_id": ranked[0]["content_id"],
                "caveat": "观察数据不代表因果，不调整权限或额度",
            }
        )
    if suggestions:
        ids = list({e["content_id"] for item in suggestions for e in item["evidence"]})
        with store.connection() as db:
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
    result = {
        "day": day,
        "suggestions": suggestions,
        "reason": "同口径有数值的内容指标排序"
        if suggestions
        else "需要至少两篇不同稿件的同口径数值指标",
    }
    store.put(
        "review",
        result,
        f"review:{day}" + (f":manual:{scope.batch}" if scope and scope.batch else ""),
    )
    from .operator_memory import remember, identity

    for item in suggestions:
        legacy = [
            {k: r.get(k) for k in ("id", "content_id", "value", "source", "title")}
            for r in item["evidence"]
        ]
        # Re-running an old report must keep the original ID and its human decision.
        key = identity("内容实验", item["text"], legacy)
        remember(
            store,
            "内容实验",
            item["text"],
            item["evidence"],
            platform=item["platform"],
            key=key,
        )
    return result

"""Trim decision context before calling the model. Keep the full ledgers for review."""

from ..metric_basis import basis, daily
from ..model_inputs import pack


def business(plan, topic):
    rows = plan.get("topics", [])
    important = {topic, plan.get("focus")}
    ordered = sorted(rows, key=lambda r: r["topic_id"] not in important)
    summaries = []
    for row in ordered[:8]:
        item = {
            key: row.get(key)
            for key in (
                "topic_id",
                "topic",
                "reason",
                "remaining",
                "direction",
                "feedback",
                "quality",
                "caution",
                "publish_at",
            )
        }
        if row["topic_id"] == topic:
            item["signals"] = [
                {
                    k: s.get(k)
                    for k in (
                        "dimension",
                        "definition",
                        "account_id",
                        "windows",
                        "window_hours",
                        "missing",
                        "name",
                        "previous",
                        "value",
                        "samples",
                        "unit",
                        "platform",
                    )
                }
                for s in row["signals"][:8]
            ]
        summaries.append(item)
    return {
        "focus": plan.get("focus"),
        "topics": summaries,
        "other_topics": max(0, len(rows) - len(summaries)),
    }


def measures(metrics, due, *, focus=None):
    required = set()
    for row in due:
        required.update(row.get("trial_subjects", []))
        for group in row.get("comparisons", []):
            required.update(group["observed"] + group["controls"])
    def priority(row):
        # Existing trial evidence retains precedence. Never expand the authorized
        # set, or count observations outside the selected account and week.
        if row["id"] in required or str(row["content_id"]) in required:
            return 0
        if focus and (row.get("day") or "") >= focus[1] and basis(row) == focus[0]:
            return 1
        return 2

    ranked = sorted(daily(metrics), key=priority)
    # The local comparison ledger owns the external identity used for deduplication.
    return pack([{k: v for k, v in row.items() if k != "publication_key"} for row in ranked], 40, 11500)


def compact(data):
    """Limit individual collections without silently cutting instructions or citations."""
    result = {**data, "tasks": pack(data["tasks"], 16, 12500)}
    if "review_due" in data:
        result["review_due"] = pack(data["review_due"], 12, 9500)
    return result


def restrict_citations(response, metrics):
    """Only allow model citations from this prompt. Numerical review still uses the ledger."""
    visible = {m["id"] for m in metrics}
    for item in [*response.get("reviews", []), response.get("weekly")]:
        if not isinstance(item, dict):
            continue
        ids = item.get("metric_ids")
        if not isinstance(ids, list) or any(
            not isinstance(k, str) or k not in visible for k in ids
        ):
            item["metric_ids"] = []

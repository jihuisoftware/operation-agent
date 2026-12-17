"""Retrieve bounded, attributable passages from the task's own source set."""

import json

from .operator_memory import terms
from .model_inputs import MAX_INPUT_CHARS, pack
from .organization_segments import segments
from .source_documents import requires_repair


def best_passage(source, query, *, relevance=None):
    blocks = segments(source) if len(source["text"]) > 900 else [source]
    best_score, selected = -1, {}
    for index, block in enumerate(blocks, 1):
        body = block["text"]
        for start in range(0, len(body), 800):
            excerpt = body[start : start + 900]
            score = relevance(source, excerpt) if relevance else len(query & terms(excerpt))
            if score > best_score:
                best_score = score
                selected = {
                    "id": source["id"],
                    "section": index,
                    "offset": start,
                    "title": str(source.get("title") or "")[:180],
                    "url": str(source.get("url") or "")[:600],
                    "day": source.get("day"),
                    "text": excerpt,
                }
    return best_score, selected


def passages(sources, day, query, *, limit=4, relevance=None):
    ranked = []
    keywords = terms(query)
    for source in sources:
        if (
            not source.get("text")
            or source.get("visibility", "public") != "public"
            or requires_repair(source)
        ):
            continue
        if source.get("revoked") or (source.get("day") or "") > day:
            continue
        score, passage = best_passage(source, keywords, relevance=relevance)
        if not passage or (relevance and not score):
            continue
        if not relevance:
            score += 2 * len(keywords & terms(passage["title"]))
        ranked.append((score, passage))
    ranked.sort(key=lambda pair: (pair[0], pair[1]["day"] or ""), reverse=True)
    return [item for _, item in ranked[:limit]]


def grounded_input(store, policy, day, data, *, sources=None, platform=""):
    """Preserve the production evidence filter, including explicitly pinned history."""
    from .operator_research import memory_input

    if not getattr(store, "workspace", None):
        return data
    query = " ".join(
        filter(
            None,
            [
                policy["topic"],
                policy["goal"],
                policy["audience"],
                *policy["keywords"],
                (data.get("selected_topic") or {}).get("title"),
                data.get("message"),
                getattr(store, "plan_instruction", ""),
            ],
        )
    )
    if sources is None:
        from .source_library import available_sources

        sources = available_sources(store, policy, day)
    material = passages(sources, day, query)
    result = memory_input(store, day, query, {**data, "platform": platform})
    if result.get("business_experience"):
        base = {k: v for k, v in result.items() if k != "business_experience"}
        capacity = MAX_INPUT_CHARS - len(json.dumps(base, ensure_ascii=False)) - 100
        result["business_experience"] = pack(result["business_experience"], 5, capacity)
    available = MAX_INPUT_CHARS - len(json.dumps(result, ensure_ascii=False)) - 100
    excerpts = pack(material, 4, available)
    if excerpts:
        result = {**result, "reference_passages": excerpts}
    return result


def record_usage(store, day, data):
    if not store.workspace or not store.current_run_id or not isinstance(data, dict):
        return
    rows = data.get("business_experience", [])
    evidence = data.get("reference_passages", [])
    if not rows and not evidence:
        return
    store.event(
        "operator_evidence",
        {
            "day": day,
            "task_id": getattr(store, "plan_task_id", None),
            "experiences": [
                {"id": row["id"], "revision": row["revision"]} for row in rows
            ],
            "references": [
                {"id": r["id"], "section": r["section"], "title": r["title"]}
                for r in evidence
            ],
        },
    )

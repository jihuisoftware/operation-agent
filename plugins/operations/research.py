"""Deduplicated evidence and saved topic briefs; collection lives in collection.py."""

from .collection_validation import fingerprint


def distinct_sources(store, day):
    seen, records = set(), []
    for row in store.objects("source"):
        if row.get("day") != day or not row.get("text") or fingerprint(row["text"]) in seen:
            continue
        seen.add(fingerprint(row["text"]))
        records.append(row)
    return records


def save_brief(store, day, result, sources, *, scope_topic=None, version=None):
    known = {s["id"]: s for s in sources}
    for fact in result.get("facts", []):
        if not isinstance(fact, dict) or not fact.get("source_ids") or not set(fact["source_ids"]) <= set(known):
            raise ValueError("信息结论缺少有效来源依据")
    if result.get("creative_stamp") and "topics" in result:
        result = dict(result)
        result["creative_topics"] = result.pop("topics")
    elif result.get("publication_feedback") and "topics" in result:
        # Older clients cannot check withdrawal. Keep the immutable recommendations
        # outside their automatic selection path. User selections are independent.
        result = dict(result)
        result["feedback_topics"] = result.pop("topics")
    return store.put("brief", {"day": day, "result": result, "source_ids": list(known),
                               "scope_topic": scope_topic, "version": version})


def proposals(result):
    if result.get("creative_stamp") and "creative_topics" in result:
        return result["creative_topics"]
    if result.get("publication_feedback") and "feedback_topics" in result:
        return result["feedback_topics"]
    return result.get("topics", [])


def apply_brief(store, db, brief):
    """Validate and update live source rows in the transaction inserting the brief."""
    from .agent_evidence import source_in
    from .outcomes import StageSkipped
    from .store import encoded

    if db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0] != brief["version"]:
        raise StageSkipped("选题期间规则已变更，未保存新结果")
    result = brief["result"]
    if refs := result.get("publication_feedback"):
        from .topic_feedback import check
        check(store, db, refs)
    policy = {"topic": brief["scope_topic"]}
    current = {}
    for item in result["organized_evidence"]:
        try:
            current[item["id"]] = source_in(db, policy, item, debug_id=brief.get("debug_id"))
        except ValueError as exc:
            raise StageSkipped("选题资料已变更或撤回，未保存本轮结果") from exc
        if not db.execute("SELECT 1 FROM objects WHERE id=? AND kind='organized_source'",
                          (item["organization_id"],)).fetchone():
            raise StageSkipped("整理资料已移除，请重新选题")
    for summary in result.get("summaries", []):
        if not isinstance(summary, dict) or not isinstance(summary.get("summary"), str):
            continue
        source = current.get(summary.get("source_id"))
        if source:
            source.update(summary=summary["summary"][:2000], topics=summary.get("topics", []))
            db.execute("UPDATE objects SET data=? WHERE id=? AND kind='source'", (encoded(source), source["id"]))

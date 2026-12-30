"""Read only the evidence admitted by the current task. Model arguments never grant access."""

import hashlib
import json

from .model_inputs import fields


def _source(access, item):
    if item["id"] in access.failed_reads:
        raise ValueError
    with access.store.connection() as db:
        debug_id = getattr(access.store, "debug_id", None) if access.role in ("topics", "content") else None
        try:
            return source_in(db, access.policy, item, debug_id=debug_id)
        except ValueError:
            if access.role == "content":
                access.failed_reads.add(item["id"])
                if all(row["id"] in access.failed_reads for row in _rows(access)):
                    access.remaining = 0
            raise


def visible_source(source, debug_id):
    return (
        source.get("visibility", "public") == "public"
        and not source.get("revoked")
        and (not source.get("debug_id") or source["debug_id"] == debug_id)
    )


def eligible_source(db, policy, identity, *, debug_id=None):
    """Resolve current visibility, ownership and material identity in one transaction."""
    from .organization import material_id
    from .recycle_materials import blocked

    row = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (identity,)).fetchone()
    if not row:
        raise ValueError
    source = {**json.loads(row[0]), "id": identity}
    if (
        not visible_source(source, debug_id)
        or not source.get("text")
        or not db.execute(
            "SELECT ? COLLATE ops_topic=?",
            (source.get("scope_topic", policy["topic"]), policy["topic"]),
        ).fetchone()[0]
        or blocked(db, source.get("url"))
    ):
        raise ValueError
    signature = material_id(policy, source)
    if db.execute(
        "SELECT 1 FROM objects WHERE id=? AND kind IN ('removed_material','recycled_organized_source')",
        (signature,),
    ).fetchone():
        raise ValueError
    return source, signature


def source_in(db, policy, item, *, debug_id=None):
    """Recheck the authorized document in the caller's read or commit transaction."""
    source, signature = eligible_source(db, policy, item["id"], debug_id=debug_id)
    if "content_signature" in item:
        if hashlib.sha256(source["text"].encode()).hexdigest() != item["content_signature"]:
            raise ValueError
    elif item.get("organization_id") != signature:
        raise ValueError
    return source


def _rows(access):
    rows = access.data.get("evidence" if access.analytics else "sources", [])
    if access.role == "content":
        return [row for row in rows if row.get("role") != "仅作灵感"]
    return rows


def _find(rows, identity):
    for item in rows:
        if item["id"] == identity:
            return item
    raise ValueError


def _snippet(row, query, size):
    text = row.get("text", "")
    offset = text.casefold().find(query.casefold())
    title = str(row.get("title") or "")[:240]
    if offset < 0 and query.casefold() not in title.casefold():
        return None
    start = max(0, offset - size // 3)
    return {
        "id": row["id"],
        "title": title,
        "text": text[start : start + size],
        "offset": start,
        "truncated": bool(start or len(text) > size or row.get("truncated")),
    }


def read(access, args):
    if access.research:
        row = access.research.lookup(args["id"])
        snippet = _snippet(row, args.get("query", ""), 4000)
        if not snippet:
            return {"error": "未找到匹配原文"}
        return {**snippet, "citation_passage": access.research.evidence[row["id"]]}
    item = _find(_rows(access), args["id"])
    row = _source(access, item)
    return _snippet(row, args.get("query", ""), 4000) or {"error": "未找到匹配原文"}


def collect_search(access, args):
    return access.research.discover(args["index"], args.get("english"))


def search(access, args):
    query = args["query"]
    if access.research:
        return access.research.local_search(query)
    matches = []
    for item in _rows(access):
        if item["id"] in access.failed_reads:
            continue
        if access.analytics and "organization_id" not in item:
            # Exactly the metric projection that passed the visibility and model grants.
            match = _snippet({"id": item["id"], "text": json.dumps(item, ensure_ascii=False)}, query, 600)
        else:
            match = _snippet(_source(access, item), query, 600)
        if match:
            matches.append(match)
        if len(matches) >= 3:
            break
    return {"sources": matches}


def published(access, args):
    from .content_history import published as articles

    rows = articles(access.store, access.policy, access.day)
    if access.role == "topics":
        visible = {row["id"] for row in access.data["recent_content"]}
        rows = [row for row in rows if row["id"] in visible]
    matches = [_snippet({**row, "text": row.get("body", "")}, args["query"], 500) for row in rows]
    return {"articles": [item for item in matches if item][:3]}


def note(access, args):
    row = _find(access.data["candidates"], args["id"])
    return {
        k: str(v)[:1500]
        for k, v in fields(row, ("id", "title", "text", "body", "description", "tags")).items()
    }


def comments(access, args):
    _find(access.data["candidates"], args["id"])
    if not access.account:
        return {"comments": []}
    with access.store.connection() as db:
        rows = db.execute(
            "SELECT day,json_extract(data,'$.text') FROM actions WHERE kind='comment' AND state='confirmed' "
            "AND version=(SELECT version FROM settings WHERE id=1) AND json_extract(data,'$.target')=? AND json_extract(data,'$.account_id')=? "
            "ORDER BY created DESC LIMIT 5",
            (args["id"], access.account),
        ).fetchall()
    return {"comments": [{"day": day, "text": text[:500]} for day, text in rows if text]}


def history(access, args):
    from .artifact_inputs import analysis

    report = analysis(access.store, "industry_report", access.policy, access.day)
    if not report or report.get("debug_id") or report["version"] != access.analytics["version"]:
        return {"findings": []}
    current = {row["id"]: row for row in _rows(access)}
    valid = {
        row["id"]
        for row in report["evidence"]
        if row["id"] in current and fields(row, current[row["id"]]) == current[row["id"]]
    }
    for identity in valid:
        if "organization_id" in current[identity]:
            _source(access, current[identity])
    matches = []
    for item in report["findings"]:
        if (
            item["visibility"] != access.data["visibility"]
            or not item["evidence_ids"]
            or not set(item["evidence_ids"]) <= valid
        ):
            continue
        if args["query"].casefold() in (item["title"] + item["text"]).casefold():
            matches.append(fields(item, ("title", "text", "scope", "evidence_ids")))
        if len(matches) >= 3:
            break
    return {"findings": matches}


def verify(access, args):
    from .learning.research import collect_public, public_sources
    from .collection_ledger import budget

    index, terms = args["index"], access.terms
    store = access.store
    if (
        type(index) is not int
        or not 1 <= index <= len(terms)
        or access.verified
        or (store.run_options or {}).get("read_limit", 1) < 1
        or (getattr(store, "read_allocations", None) or {}).get("industry", 1) < 1
        or budget(store, access.day) >= access.policy["limits"]["source"]
    ):
        raise ValueError
    access.verified = True
    queries = [access.policy["topic"] + " " + terms[index - 1]]
    collect_public(store, access.policy, access.day, None, queries, 1)
    rows = public_sources(store, access.policy, access.day, queries=queries)
    return {
        "reference_only": True,
        "matches": [
            {"title": str(row.get("title") or "")[:200], "text": row["text"][:700]} for row in rows[:2]
        ],
    }


def learn(access, args):
    result = access.research.tool_search(args, access.data["options"])
    if access.agent._api_call_count + 1 >= access.agent.max_iterations:
        result["options"] = []
    return result

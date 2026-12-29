"""Publication evidence is bound to public, complete, still accessible source editions."""
import json

CHANGED = "来源依据已变化或不可用，请重新核对资料后再审核"
INCOMPLETE = "引用来源正文不完整，请先补全正文并核对稿件"


def document(db, policy, identity, debug_id=None):
    from .agent_evidence import eligible_source
    from .source_documents import requires_repair

    try:
        source, signature = eligible_source(db, policy, identity, debug_id=debug_id)
    except ValueError as exc:
        raise ValueError(CHANGED) from exc
    if requires_repair(source):
        raise ValueError(INCOMPLETE)
    return source, signature


def snapshot(db, policy, content, *, cache=None, parent=None):
    """Cache only within the caller's card projection, never across a write boundary."""
    ids = content.get("source_ids", [])
    if not isinstance(ids, list) or any(not isinstance(key, str) for key in ids):
        raise ValueError(CHANGED)
    versions = {} if cache is None else cache
    expected = content.get("organization_ids")
    result = {}
    for identity in ids:
        key = (identity, content.get("debug_id"))
        if key not in versions:
            try:
                versions[key] = document(db, policy, *key)[1]
            except ValueError:
                # The exception applies only to this manuscript, never to another card sharing the cache.
                from .retained_citations import retained
                edition = retained(db, policy, content if parent is None else parent, identity)
                if not edition:
                    raise
                result[identity] = edition
                continue
        if expected and versions[key] not in expected:
            raise ValueError(CHANGED)
        result[identity] = versions[key]
    return result


def bind(content, parent, signatures):
    """Retain the evidence for each surviving citation, binding new or unversioned ones once."""
    existing = {item["id"]: item for item in parent.get("organized_evidence", [])}
    originals = set(parent.get("source_ids", []))
    previous = parent.get("organization_ids", [])
    evidence = []
    for key, revision in signatures.items():
        if key in originals and previous and revision not in previous:
            raise ValueError(CHANGED)
        item = existing.get(key, {})
        if item.get("organization_id", revision) != revision:
            raise ValueError(CHANGED)
        evidence.append({**item, "id": key, "organization_id": revision})
    if evidence:
        content.update(organized_evidence=evidence, organization_ids=list(signatures.values()))
    else:
        content.pop("organized_evidence", None)
        content.pop("organization_ids", None)


def confirm(content, signatures, request, *, from_card):
    if from_card and signatures and not content.get("organization_ids") and "confirmed_sources" not in request:
        raise ValueError("请刷新稿件并核对所引用的资料版本")
    if "confirmed_sources" in request and request["confirmed_sources"] != signatures:
        raise ValueError("资料依据已变化，请重新确认")


def _same_editions(content, approval, live):
    # Earlier automatic checks may carry editions on the immutable manuscript only.
    if "source_signatures" not in approval:
        return bool(content.get("organization_ids"))
    return live == approval["source_signatures"]


def current(db, content, approval, policy=None):
    from .policy import stored_policy

    expected = approval.get("source_signatures")
    if not content.get("source_ids"):
        return not expected
    if policy is None:
        policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    try:
        live = snapshot(db, policy, content)
    except ValueError:
        return False
    return _same_editions(content, approval, live)


def can_allocate(db, release, policy):
    # Reviews have not persisted their signatures during initial allocation.
    # Reallocation of an earlier review must re-read its exact cited editions.
    if not release.get("source_signatures"):
        return True
    row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (release["content_id"],)).fetchone()
    return bool(row and current(db, json.loads(row[0]), release, policy))


def annotate(db, rows, raw=None):
    from .policy import stored_policy

    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    cache = {}
    for index, row in enumerate(rows):
        if row.get("publication_state"):
            continue
        content = json.loads(raw[index]["manuscript_json"]) if raw is not None else row
        if not content.get("source_ids"):
            continue
        decision = row.get("automatic_review") or {}
        try:
            signatures = snapshot(db, policy, content, cache=cache)
        except ValueError as exc:
            row["material_problem"] = str(exc)
        else:
            row["source_signatures"] = signatures
            release = row.get("release") or {}
            if release.get("state") in ("scheduled", "waiting_slot") and not _same_editions(content, release, signatures):
                row["material_problem"] = CHANGED
            if _same_editions(content, decision, signatures):
                continue
        if decision.get("approved"):
            row["automatic_review"] = {**decision, "approved": False, "reason": CHANGED}

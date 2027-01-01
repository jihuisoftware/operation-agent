"""An already bound manuscript can keep an edition after local library cleanup."""
import json

from .agent_evidence import visible_source
from .store import encoded


def _proof(source, policy):
    from .organization import material_id
    from .recycle_materials import marker, url_key
    from .source_documents import requires_repair

    if not visible_source(source, None) or not source.get("text") or requires_repair(source):
        return {}
    return {
        "edition": material_id(policy, source),
        "topic": source.get("scope_topic", policy["topic"]),
        "block_key": marker("source-block", url_key(source.get("url"))),
    }


def purge_proof(db, key):
    """Keep only the edition and scope checks, never the recycled text, URL or title."""
    row = db.execute("SELECT data FROM child.objects WHERE kind='recycled_source' AND id=?", (key,)).fetchone()
    if not row:
        return "{}"
    policy = json.loads(db.execute("SELECT data FROM child.settings WHERE id=1").fetchone()[0])
    proof = _proof({**json.loads(row[0]), "id": key}, policy)
    return encoded(proof)


def retained(db, policy, parent, key):
    versions = parent.get("organization_ids")
    if not isinstance(versions, list) or not versions or key not in parent.get("source_ids", []):
        return None
    row = db.execute("SELECT kind,data FROM objects WHERE id=? AND kind IN "
                     "('source','recycled_source','removed_material')", (key,)).fetchone()
    if not row:
        return None
    kind, raw = row
    proof = json.loads(raw) if kind == "removed_material" else _proof({**json.loads(raw), "id": key}, policy)
    edition = proof.get("edition")
    if not edition or edition not in versions:
        return None
    if kind == "source" and not db.execute(
        "SELECT 1 FROM objects WHERE id=? AND kind IN ('recycled_organized_source','removed_material')", (edition,)
    ).fetchone():
        return None
    if not db.execute("SELECT ? COLLATE ops_topic=?", (proof["topic"], policy["topic"])).fetchone()[0]:
        return None
    if db.execute("SELECT 1 FROM objects WHERE kind='source_block' AND id=?", (proof["block_key"],)).fetchone():
        return None
    return edition


def covered(db, content):
    from .policy import stored_policy

    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    ids = set()
    for key in content.get("source_ids", []):
        edition = retained(db, policy, content, key)
        if edition:
            ids.update((key, edition))
    return ids


def saved_notes(item):
    notes = {field: item[field] for field in ("summary", "facts", "uncertainties") if item.get(field)}
    if notes:
        return "成稿时保留的整理摘要（非原文，仅供核对已记录内容）\n" + encoded(notes)
    return ""


def review_inputs(store, policy, content, sources):
    """Use only the manuscript's own notes for a removed source, never the deleted body."""
    missing = set(content.get("source_ids", [])) - {s["id"] for s in sources}
    if not missing or not content.get("organized_evidence"):
        return sources
    saved = []
    with store.connection() as db:
        for item in content["organized_evidence"]:
            key = item.get("id")
            if key not in missing:
                continue
            edition = retained(db, policy, content, key)
            if not edition or edition != item.get("organization_id"):
                continue
            if text := saved_notes(item):
                saved.append({"id": key, "text": text, "truncated": True, "retained_summary": True})
    return [*sources, *saved]

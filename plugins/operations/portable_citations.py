"""Carry only public editions referenced by the current manuscript, without read or write authority."""
import hashlib
import re

from .source_refresh import public_history
from .store import encoded

INVALID = "备份中的引用历史缺失或不匹配，请使用完整备份"
FORMAT = 7
FIELDS = {"title", "text", "scope_topic", "original_topic_label", "published_at", "organization_protocol",
          "text_revision", "author", "document_version", "truncated", "archived_at", "image_migration_signature"}


def _digest(data):
    return hashlib.sha256(encoded(data).encode()).hexdigest()


def _public(item, policy):
    return (not item.get("debug_id") and not item.get("revoked") and item.get("visibility", "public") == "public"
            and item.get("scope_topic", policy["topic"]) == policy["topic"])


def _needed(objects, policy):
    needed = {}
    for row in objects:
        data = row["data"]
        if row["kind"] in ("content", "declined_content") and _public(data, policy) and data.get("organization_ids"):
            for identity in data.get("source_ids", []):
                needed.setdefault(identity, set()).update(data["organization_ids"])
    return needed


def _archive(data):
    # Do not carry extraction payloads, image links, permissions or a pointer to an omitted edition.
    fields = {key: data[key] for key in FIELDS if key in data}
    if not data.get("organization_protocol"):
        fields.pop("author", None)
    return fields


def _eligible(db, policy, source, needed):
    from .organization import material_id
    from .recycle_materials import blocked, reference_problem

    if not source.get("text") or not _public(source, policy) or blocked(db, source.get("url")):
        return
    remaining = needed - {material_id(policy, source)}
    for old in public_history(db, source):
        if not remaining:
            break
        if not _public(old, policy):
            break
        signature = material_id(policy, old)
        if signature in remaining:
            if not reference_problem(db, {"organization_ids": [signature]}):
                yield _archive(old)
            remaining.remove(signature)


def _guard(business, topic, objects):
    citations = [(row["id"], _digest(row["data"]), row["cited_editions"])
                 for row in objects if "cited_editions" in row]
    return _digest([business, topic, citations]) if citations else None


def capture(db, scope, policy, objects):
    needed = _needed(objects, policy)
    for row in objects:
        key = row["id"]
        if row["kind"] != "source" or key not in needed or not row["data"].get("previous_revision"):
            continue
        editions = list(_eligible(db, policy, {**row["data"], "id": key}, needed[key]))
        if editions:
            row["cited_editions"] = editions
    guard = _guard(scope["business_id"], scope["id"], objects)
    return {"citation_guard": guard} if guard else {}


def _validate(old):
    if (not isinstance(old, dict) or not set(old) <= FIELDS or not isinstance(old.get("text"), str)
            or not old["text"] or not isinstance(old.get("archived_at"), str)):
        raise ValueError(INVALID)
    alias = old.get("image_migration_signature")
    if alias is not None and (not isinstance(alias, dict) or set(alias) != {"localized", "original"}
                              or not all(isinstance(value, str) and re.fullmatch(r"organized:[0-9a-f]{64}", value)
                                         for value in alias.values())):
        raise ValueError(INVALID)
    if any(isinstance(value, (dict, list)) for key, value in old.items() if key != "image_migration_signature"):
        raise ValueError(INVALID)


def envelope(topics, base):
    # Older readers ignore extra object fields. Reject instead of silently
    # losing the only copy of a cited edition on their next export.
    if any(topic.get("citation_guard") for topic in topics):
        return {"schema": FORMAT, "base_schema": base}
    return {"schema": base}


def base_schema(data):
    extended = data["schema"] == FORMAT
    if extended != any(topic.get("citation_guard") for topic in data["topics"]):
        raise ValueError(INVALID)
    if not extended:
        return data["schema"]
    base = data.get("base_schema")
    if type(base) is not int or base not in (2, 3, 4, 5, 6):
        raise ValueError(INVALID)
    return base


def verify(business, topic):
    objects = topic["objects"]
    guard = _guard(business, topic["id"], objects)
    if topic.get("citation_guard") != guard:
        raise ValueError(INVALID)
    if not guard:
        return
    from .organization import material_id
    policy = topic["policy"]
    needed = _needed(objects, policy)
    for row in objects:
        if "cited_editions" not in row:
            continue
        entries, source = row["cited_editions"], {**row["data"], "id": row["id"]}
        if (row["kind"] != "source" or not _public(source, policy)
                or not isinstance(entries, list) or not entries):
            raise ValueError(INVALID)
        remaining = needed.get(row["id"], set()) - {material_id(policy, source)}
        for old in entries:
            _validate(old)
            signature = material_id(policy, dict(old, id=row["id"], url=source.get("url")))
            if not _public(old, policy) or signature not in remaining:
                raise ValueError(INVALID)
            remaining.remove(signature)


def restore(db, row):
    # The original chain may include uncited or private intermediates. Rebuild
    # only the retained links, without touching the source profile.
    source = dict(row["data"])
    previous = None
    for old in reversed(row["cited_editions"]):
        value = dict(old, id=row["id"], source_id=row["id"], url=source.get("url"))
        if previous:
            value["previous_revision"] = previous
        previous = "source-revision:" + row["id"] + ":" + _digest(value)
        db.execute("INSERT INTO objects VALUES (?,'source_revision',?,?)",
                   (previous, encoded(value), value["archived_at"]))
    source["previous_revision"] = previous
    return source

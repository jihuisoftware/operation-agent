"""Keep the business image library independent of lazy topic mirrors during transfer."""
import json
import re

from .folder_files import verified_bytes
from .store import encoded

FILES = {"asset": "assets", "source_image": "reference-images"}


def media_name(row, business, topic):
    data = row["data"]
    name = data.get("file") if isinstance(data, dict) else None
    identity = row["id"]
    if row["kind"] == "source_image":
        identity = identity.removeprefix("reference-image:")
    if (not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{64}(?:\.(?:jpeg|jpg|webp|png))?", name)
            or name.split(".")[0] != identity or data.get("sha256", identity) != identity
            or data.get("business_id", business) != business or data.get("topic_id", topic) != topic):
        raise ValueError("备份素材标识或归属不一致")
    return FILES[row["kind"]] + "/" + name


def _shared(db, business):
    rows = db.execute("SELECT id,kind,data,created FROM resources WHERE business_id=? AND kind='asset' ORDER BY id",
                      (business,))
    result = {}
    for record in rows:
        data = json.loads(record["data"])
        if data.get("debug_id"):
            continue
        if data.get("business_id", business) != business:
            raise ValueError("共享素材不属于当前业务")
        result[record["id"]] = {**dict(record), "data": data}
    return result


def _mirror(row, business, topic):
    return {**row, "data": {**row["data"], "business_id": business, "topic_id": topic}}


def _align(topics, business, shared):
    # Use the same topic-object format old importers understand. Never open
    # a Store to synchronize the source while its databases are locked.
    missing = dict(shared)
    for topic in topics:
        for row in topic["objects"]:
            if row["kind"] == "asset" and row["id"] in shared:
                row.update(_mirror(shared[row["id"]], business, topic["id"]))
                missing.pop(row["id"], None)
    if not missing:
        return
    anchor = topics[0]
    for row in anchor["objects"]:
        # Pre-namespace reference images could use the raw digest as their key.
        if row["kind"] == "source_image" and row["id"] in missing:
            row["id"] = "reference-image:" + row["id"]
    anchor["objects"].extend(_mirror(row, business, anchor["id"]) for row in missing.values())


def capture(db, business, stores, topics, archive):
    _align(topics, business, _shared(db, business))
    files = {}
    for store, topic in zip(stores, topics, strict=True):
        for row in topic["objects"]:
            if row["kind"] not in FILES:
                continue
            name = media_name(row, business, topic["id"])
            if name not in files:
                raw = verified_bytes(store, row["kind"], row["id"].removeprefix("reference-image:"), row["data"]["file"])
                files[name] = len(raw)
                archive.writestr(name, raw)
    return files


def install(db, business, topics):
    # A legacy archive can contain unsynchronized copies. Keep a withdrawal
    # over an earlier active copy, regardless of which topic opens first.
    assets = {}
    for topic in topics:
        for row in topic["objects"]:
            if row["kind"] != "asset":
                continue
            previous = assets.get(row["id"])
            if previous is None or _priority(row) > _priority(previous):
                assets[row["id"]] = row
    for row in assets.values():
        data = {**row["data"], "authorized": False}
        db.execute("INSERT INTO resources VALUES (?,'asset',?,?,?)",
                   (business, row["id"], encoded(data), row["created"]))


def _priority(row):
    data = row["data"]
    return bool(data.get("revoked")), data.get("consent_withdrawn_at") or ""

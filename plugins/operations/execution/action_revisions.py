"""Pin manual decisions to the displayed action and its workspace, across desktop windows."""

import json

from ..assistant_scope import fingerprint

# Only the stored columns participate. Library queries also project cursor and progress labels.
COLUMNS = ("id", "day", "version", "kind", "target", "state", "data", "result", "created")


def _owner(store):
    scope = store.scope or {}
    return fingerprint(
        [
            str(store.path),
            scope.get("business_id"),
            scope.get("id"),
            scope.get("account"),
            scope.get("run_epoch"),
        ]
    )


def revision(store, row):
    return _owner(store) + "." + fingerprint({key: row[key] for key in COLUMNS})


def expected(store, body):
    # Older clients send no revision. A present but malformed field must never
    # downgrade a versioned request into an unconditional one.
    if "action_revision" not in body:
        return None
    value = body["action_revision"]
    if isinstance(value, str):
        owner, _, digest = value.partition(".")
        if owner == _owner(store) and len(digest) == 64:
            return digest
    raise ValueError("动作归属或核对版本已变化，请刷新后重新核对")


def check(row, expected):
    if expected is not None and (not row or fingerprint(dict(row)) != expected):
        raise ValueError("动作已变化，请刷新后重新核对")


def present(store, row, fields=None):
    item = {key: row[key] for key in fields} if fields else dict(row)
    if row["kind"] != "dm":
        item["action_revision"] = revision(store, row)
    return item


def annotate(store, db, items):
    """Keep compact projections small. Read the same SQLite snapshot as the list."""
    if not items:
        return
    rows = db.execute(
        "SELECT * FROM actions WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps([item["id"] for item in items]),),
    )
    versions = {row["id"]: revision(store, row) for row in rows if row["kind"] != "dm"}
    for item in items:
        if item["id"] in versions:
            item["action_revision"] = versions[item["id"]]

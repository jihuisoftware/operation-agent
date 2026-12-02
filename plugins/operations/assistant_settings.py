"""Metadata edits share one transaction with their directory label, history and tool receipt."""

import json
import uuid

from .assistant_scope import record, receipt
from .policy import now_iso, stored_policy, validate_policy
from .store import encoded

FIELDS = {"topic", "goal", "style", "keywords", "audience"}


def save(db, store, previous, policy, version):
    stamp = now_iso()
    if store.workspace and previous["topic"] != policy["topic"]:
        db.execute(
            "INSERT OR IGNORE INTO directory.assistant_aliases VALUES (?,?)",
            (store.scope["id"], previous["topic"]),
        )
        db.execute(
            "UPDATE directory.topics SET name=? WHERE id=?",
            (policy["topic"], store.scope["id"]),
        )
    db.execute(
        "INSERT OR IGNORE INTO objects VALUES (?,'policy',?,?)",
        (f"policy:{version}", encoded({"version": version, "policy": previous}), stamp),
    )
    snapshot = db.execute(
        "SELECT data FROM objects WHERE id=? AND kind='policy'", (f"policy:{version}",)
    ).fetchone()
    floor = json.loads(snapshot[0]).get("authorization_floor", version)
    version += 1
    db.execute(
        "UPDATE settings SET version=?,data=? WHERE id=1", (version, encoded(policy))
    )
    db.execute(
        "INSERT INTO objects VALUES (?,'policy',?,?)",
        (
            f"policy:{version}",
            encoded(
                {"version": version, "policy": policy, "authorization_floor": floor}
            ),
            stamp,
        ),
    )
    store.write_event(
        db,
        "policy",
        {"version": version, "enabled": policy["enabled"], "paused": policy["paused"]},
    )
    return version


def edit(store, patch, expected, key, actor, sig):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        table = "directory.assistant_receipts"
        prior = receipt(db, key, sig, table)
        if prior:
            return prior["result"]
        row = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        live = db.execute(
            "SELECT t.archived,b.archived FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id WHERE t.id=?",
            (store.scope["id"],),
        ).fetchone()
        if not live or any(live) or row["version"] != expected:
            raise ValueError("对象已归档或版本已变化，请刷新")
        before = stored_policy(json.loads(row["data"]))
        after = validate_policy({**before, **patch})
        changes = {
            k: {"before": before[k], "after": after[k]}
            for k in patch
            if before[k] != after[k]
        }
        version = save(db, store, before, after, expected) if changes else expected
        result = {
            "topic_id": store.scope["id"],
            "business_id": store.scope["business_id"],
            "name": after["topic"],
            "version": version,
            "previous_version": expected,
            "changes": changes,
        }
        record(db, table, key, actor, store.scope["id"], sig, "completed", result)
        store.write_event(
            db, "assistant_change", {"session_id": actor, "request_id": key, **result}
        )
        return result


def copy_topic(directory, source, name, expected, key, actor, sig, expected_flow):
    from .store import Store
    from .workspace_topics import new_policy

    policy, _ = new_policy(directory, name, source["business_id"], "", source["id"])
    identity = uuid.uuid5(uuid.NAMESPACE_URL, key).hex
    file = f"topics/{identity}.db"
    # A private, deterministic file can be reopened after an interrupted create.
    Store(directory.root / file)
    with directory.connection() as db:
        db.execute("ATTACH DATABASE ? AS child", (str(directory.root / file),))
        db.execute(
            "ATTACH DATABASE ? AS parent",
            (str(directory.root / source["file"]),),
        )
        db.execute("BEGIN IMMEDIATE")
        prior = receipt(db, key, sig)
        if prior:
            return prior["result"]
        if db.execute("SELECT version FROM parent.settings").fetchone()[0] != expected:
            raise ValueError("复制来源的配置版本已变化")
        live = db.execute(
            "SELECT t.archived,b.archived FROM topics t JOIN businesses b ON b.id=t.business_id WHERE t.id=? AND b.id=?",
            (source["id"], source["business_id"]),
        ).fetchone()
        if not live or any(live):
            raise ValueError("复制来源已归档")
        saved_flow = db.execute(
            "SELECT data FROM parent.objects WHERE kind='workflow_version' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        previous_flow = (
            json.loads(saved_flow[0]) if saved_flow else {"nodes": None, "version": 0}
        )
        if previous_flow["version"] != expected_flow:
            raise ValueError("复制来源的流程版本已变化")
        if previous_flow["nodes"] is not None:
            db.execute(
                "INSERT INTO child.objects VALUES ('workflow:1','workflow_version',?,?)",
                (encoded({"version": 1, "nodes": previous_flow["nodes"]}), now_iso()),
            )
        db.execute(
            "INSERT INTO topics(id,business_id,name,file) VALUES (?,?,?,?)",
            (identity, source["business_id"], name, file),
        )
        db.execute(
            "UPDATE child.settings SET version=0,data=? WHERE id=1", (encoded(policy),)
        )
        db.execute(
            "INSERT OR REPLACE INTO child.objects VALUES ('policy:0','policy',?,?)",
            (encoded({"version": 0, "policy": policy}), now_iso()),
        )
        result = {
            "topic_id": identity,
            "business_id": source["business_id"],
            "copied_from": source["id"],
            "name": name,
            "version": 0,
            "enabled": False,
        }
        record(
            db, "assistant_receipts", key, actor, source["id"], sig, "completed", result
        )
        db.execute(
            "INSERT INTO child.events(at,kind,data) VALUES (?,'assistant_create',?)",
            (now_iso(), encoded({**result, "request_id": key, "session_id": actor})),
        )
    return result


def install_labels(db, scope):
    aliases = []
    if scope:
        aliases = [
            r[0]
            for r in db.execute(
                "SELECT name FROM directory.assistant_aliases WHERE topic_id=? ORDER BY rowid",
                (scope["id"],),
            )
        ]
    current = (
        db.execute(
            "SELECT name FROM directory.topics WHERE id=?", (scope["id"],)
        ).fetchone()[0]
        if aliases
        else None
    )
    names = {*aliases, current}

    def stable(value):
        return aliases[0] if aliases and value in names else value

    db.create_function("ops_topic_key", 1, stable)

    def compare(left, right):
        a, b = stable(left), stable(right)
        return (a > b) - (a < b)

    db.create_collation("ops_topic", compare)
    return names if aliases else set()


def compatible(db, issued, current):
    if issued == current:
        return True
    if type(issued) is not int or issued > current:
        return False
    row = db.execute(
        "SELECT json_extract(data,'$.authorization_floor') FROM objects WHERE kind='policy' AND id=?",
        (f"policy:{current}",),
    ).fetchone()
    return bool(row and row[0] is not None and row[0] <= issued)

"""Transfer only eligible writing requirements, scoped and inactive on arrival."""
import json
import re

from ..assistant_settings import install_labels
from ..operator_memory import identity
from ..writing_style import AUTO, SCENES
from . import creative, materials, memory

INVALID = "备份中的训练记忆与业务、主题或规则不一致"
ACTIVE = ("明确要求", "已确认", "稳定")
PENDING = "待核对"


def _rules(rows):
    """Old exports may contain the same instruction from several independent reviews."""
    if not isinstance(rows, list):
        raise ValueError(INVALID)
    unique = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("scene") not in (AUTO, *SCENES)
                or row.get("state") not in (*ACTIVE, PENDING)):
            raise ValueError(INVALID)
        text = memory.instruction(row.get("text"))
        scene = row["scene"]
        unique.setdefault((scene, text), dict(scene=scene, text=text, state=row["state"]))
    return list(unique.values())


def check(row, business, topic):
    value = row["data"]
    if (not re.fullmatch("training-archive:[a-f0-9]{64}", row["id"]) or not isinstance(value, dict)
            or value.get("business_id", business) != business or value.get("topic_id", topic) != topic):
        raise ValueError(INVALID)
    rules = _rules(value.get("rules"))
    stamp = identity("training-archive", business, topic, row["id"], rules)
    if "rule_stamp" in value and value["rule_stamp"] != stamp:
        raise ValueError(INVALID)
    row["data"] = {"rules": rules, "rule_stamp": stamp}


def _current(db, scope):
    row = db.execute("SELECT data FROM objects WHERE kind='writing_preferences' AND id=?",
                     ("writing-preferences:" + scope,)).fetchone()
    return {"key": scope, "prior_keys": json.loads(row[0]).get("prior_keys", []) if row else []}


def _transferable(db, data, scope, policy):
    eligible, _ = materials.reviewed(db, data, _current(db, scope), policy, data["platform"])
    for row in memory.compiled(eligible):
        if row["state"] in ACTIVE:
            yield row
        elif row.get("pending_review") and row["state"] == "已停用":
            # An unrelated change (e.g. retention days) materializes the workbook.
            # It is not a decision to discard the remaining imported requirements.
            yield {**row, "state": PENDING}


def capture(db, store, policy):
    if not db.execute("SELECT 1 FROM objects WHERE kind='writing_training' LIMIT 1").fetchone():
        return
    # Export holds all topic reservations and the directory reservation already.
    # Bind the same directory for scope aliases and shared material checks.
    db.execute("ATTACH DATABASE ? AS directory", (str(store.workspace.path),))
    install_labels(db, store.scope)
    for key, raw, at in db.execute("SELECT id,data,created FROM objects WHERE kind='writing_training'"):
        data = creative.unpack(json.loads(raw))
        if data.get("debug_id"):
            continue
        if (data.get("business_id", store.scope["business_id"]) != store.scope["business_id"]
                or data.get("topic_id", store.scope["id"]) != store.scope["id"]):
            raise ValueError(INVALID)
        scope = key.removeprefix("writing-training:")
        rules = list(_transferable(db, data, scope, policy))
        if not rules:
            continue
        row = {"id": "training-archive:" + data["portable"], "kind": "training_archive",
               "created": at, "data": {"rules": rules}}
        check(row, store.scope["business_id"], store.scope["id"])
        yield row


def restore(db, book):
    row = db.execute("SELECT data FROM objects WHERE kind='training_archive' AND id=?",
                     ("training-archive:" + book["portable"],)).fetchone()
    if row:
        for rule in _rules(json.loads(row[0]).get("rules")):
            scene, text = rule["scene"], rule["text"]
            book["manual"].append(dict(id=identity("manual", scene, text), scene=scene, text=text,
                                       state="已停用", pending_review=True, sources=[]))

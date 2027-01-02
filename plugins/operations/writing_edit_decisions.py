"""Reconsider local edit suggestions without rolling back the entire writing profile."""

from .operator_memory import identity
from .policy import now_iso
from .writing_drafts import DraftConflict

STALE = "这条改稿决定已变化或无法单独撤销，请刷新创作偏好"


def record(current, idea, action):
    # Only the decision and its aggregate explanation belong here. Titles,
    # manuscripts and preference values stay in their original stores.
    field, = idea["changes"]
    sequence = current.get("edit_decision_revision", 0) + 1
    item = dict(id=identity("edit-decision", current["key"], sequence, idea["id"]),
                suggestion=idea["id"], kind=action, field=field, time=now_iso(),
                revision=current["revision"], scene=current["values"]["scene"], evidence=idea["evidence"])
    current.update(edit_decision_revision=sequence,
                   edit_decisions=[*current.get("edit_decisions", []), item][-30:],
                   ignored=[*current["ignored"], idea["id"]][-30:])


def _accepted(item, versions, latest):
    # Returning to the same text after a manual change is a new decision.
    # Require an unbroken history of this field since the original acceptance.
    field = item["field"]
    start = item["revision"]
    if start >= latest or start not in versions or start + 1 not in versions:
        return {"blocked": "history"}
    before = versions[start][field]
    after = versions[start + 1][field]
    result = {"before": before, "after": after}
    if before == after or any(versions.get(n, {}).get(field) != after for n in range(start + 2, latest + 1)):
        result["blocked"] = "changed"
    return result


def _view(current, item, versions):
    result = {k: item[k] for k in ("id", "kind", "field", "scene", "time", "evidence")}
    if item["kind"] == "accept":
        result.update(_accepted(item, versions, current["revision"]))
    elif item["suggestion"] not in current["ignored"]:
        result["blocked"] = "expired"
    if item.get("undone"):
        result["undone"] = item["undone"]
    result["can_undo"] = "undone" not in result and "blocked" not in result
    return result


def _versions(current):
    return {r["revision"]: r["values"] for r in [*current["history"], current]}


def display(current):
    versions = _versions(current)
    return [_view(current, item, versions) for item in reversed(current.get("edit_decisions", []))]


def undo(current, body):
    from .writing_preferences import RECOMMENDED, validate

    if body.keys() - {"action", "stamp", "platform", "decision", "outcome_stamp"}:
        raise ValueError("请单独撤销改稿决定")
    item = next((entry for entry in current.get("edit_decisions", []) if entry["id"] == body.get("decision")), None)
    if not item:
        raise DraftConflict(STALE)
    view = _view(current, item, _versions(current))
    if not view["can_undo"]:
        raise DraftConflict(STALE)
    current["edit_decision_revision"] += 1
    item["undone"] = now_iso()
    if item["kind"] == "ignore":
        current["ignored"].remove(item["suggestion"])
        return current["values"], "取消忽略改稿建议"
    # Undo the setting but keep the dismissal, just like a history restore.
    field = item["field"]
    values = validate({**current["values"], field: view["before"]})
    return values, "撤销改稿建议 · " + RECOMMENDED[field]

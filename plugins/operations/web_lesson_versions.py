"""Verified layouts kept inside a single site, operator, topic and semantic channel."""
from . import web_lessons

LIMIT = 3
DRAFT = {
    "route": ("path", "intent", "path_digest"),
    "title": ("title",),
    "body": ("body",),
    "labels": ("field_digest",),
    "order": ("order",),
}
LIST = {"route": ("path_digest",), "list": ("list",), "marker": ("marker",), "text": ("body",)}


def _saved(state):
    if "verified_history" in state:
        return state["verified_history"]
    # Early clients retained the last verified rule, but not its number.
    # Failed demonstrations can separate it from the current version.
    if state.get("previous"):
        return [{"rule": state["previous"], "version": 0}]
    return []


def replacement(state, rule, sample):
    history = _saved(state)
    if state.get("passes") == 2:
        last = {"rule": state["rule"], "version": state["version"]}
        if state.get("verified_at"):
            last["verified_at"] = state["verified_at"]
        history = [last, *(entry for entry in history if entry["rule"] != last["rule"])][:LIMIT]

    result = dict(rule=rule, passes=0, version=state.get("version", 0) + 1, samples=[sample])
    if history:
        # Keep the selected layout in the archive until the new candidate is
        # verified, so abandoning a repair does not destroy its last good copy.
        result["verified_history"] = history
        prior = next((v["rule"] for v in history if v["rule"] != rule), None)
        if prior:
            result["previous"] = prior
    return result


def _valid(rule, channel):
    if not isinstance(rule, dict):
        return False
    try:
        if channel == "draft":
            from .web_draft_lessons import _validate_rule
            _validate_rule({"rule": rule})
        else:
            from .web_notification_sections import validate
            if rule.get("channel", "legacy") != channel:
                return False
            validate({"rule": rule, "action": "inspect"})
    except ValueError:
        return False
    return True


def choices(state, channel):
    current = state["rule"]
    fields = DRAFT if channel == "draft" else LIST
    for entry in _saved(state):
        rule = entry["rule"]
        version = entry["version"]
        if (type(version) is not int or not 0 <= version < state["version"] or rule == current
                or not _valid(rule, channel)):
            continue
        changes = [name for name, keys in fields.items() if any(rule.get(k) != current.get(k) for k in keys)]
        if changes:
            yield entry, changes


def restore(state, channel, version, document):
    for entry, _ in choices(state, channel):
        if entry["version"] == version:
            return replacement(state, entry["rule"], document)
    raise ValueError(web_lessons.STALE)

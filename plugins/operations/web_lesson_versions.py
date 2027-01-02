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


def _fields(rule):
    return DRAFT if "title" in rule else LIST


def changes(current, other):
    return [name for name, keys in _fields(current).items() if any(current.get(k) != other.get(k) for k in keys)]


def visits(state, document):
    # Keep recent document digests in the original field so an older verifier
    # also rejects them. Only passes, never the length of this list, proves a visit.
    recent = [item for item in state.get("samples", []) if item != document]
    if document:
        recent.append(document)
    return recent[-3 * (LIMIT + 1):]


def suspend(state, document, *, observed=None):
    changed = changes(state["rule"], observed) if observed else []
    reason = "layout" if observed else "manual"
    return dict(state, blocked=True, samples=visits(state, document),
                suspension={"reason": reason, "changes": changed})


def suspension(state):
    # Old freezes may have come from a different client or a channel migration.
    # Do not infer their cause or return any observed field values.
    if not state.get("blocked") or not state.get("suspension"):
        return {}
    info = state["suspension"]
    if info.get("reason") == "manual":
        return {"suspension": {"reason": "manual", "changes": []}}
    changes = [key for key in _fields(state["rule"]) if key in info.get("changes", [])]
    if info.get("reason") == "layout" and changes:
        return {"suspension": {"reason": "layout", "changes": changes}}
    return {}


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

    result = dict(rule=rule, passes=0, version=state.get("version", 0) + 1, samples=visits(state, sample))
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
    for entry in _saved(state):
        rule = entry["rule"]
        version = entry["version"]
        if (type(version) is not int or not 0 <= version < state["version"] or rule == current
                or not _valid(rule, channel)):
            continue
        changed = changes(current, rule)
        if changed:
            yield entry, changed


def restore(state, channel, version, document):
    for entry, _ in choices(state, channel):
        if entry["version"] == version:
            return replacement(state, entry["rule"], document)
    raise ValueError(web_lessons.STALE)

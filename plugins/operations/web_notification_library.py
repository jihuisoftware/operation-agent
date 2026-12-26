"""Revoke lessons held by this account even after the original website layout disappears."""
import json

from . import web_lessons, web_notification_sections as sections

ACTIONS = ("library", "pause_list", "erase_list")
BINDING = web_lessons.FIELDS - {"rule", "action"}
STALE = "栏目或当前账号已变化，请重新查看已学栏目"


def validate(body):
    expected = BINDING | {"action"}
    if body["action"] != "library":
        expected |= {"issued", "channel", "review"}
    if set(body) != expected or not web_lessons.valid_binding(body):
        raise ValueError(STALE)


def _saved(db, key):
    rows = db.execute("SELECT channel,data FROM directory.web_notification_sections WHERE " + web_lessons.KEY +
                      " ORDER BY channel", key)
    result = {channel: json.loads(raw) for channel, raw in rows if channel in sections.CHANNELS}
    old = db.execute("SELECT data FROM directory.web_notification_lessons WHERE " + web_lessons.KEY, key).fetchone()
    if old:
        result["legacy"] = json.loads(old[0])
    return {channel: state for channel, state in result.items()
            if "rule" in state and state["rule"].get("channel", "legacy") == channel}


def _proof(binding, channel, state, action, issued):
    from .web_automation import digest
    return digest(["notification-library", binding, channel, state, action, issued])


def _item(binding, channel, state, now):
    blocked = bool(state.get("blocked"))
    result = {"channel": channel, "version": state["version"], "passes": state["passes"], "blocked": blocked,
              "previous": bool(state.get("previous")),
              "erase": _proof(binding, channel, state, "erase_list", now)}
    if not blocked:
        result["pause"] = _proof(binding, channel, state, "pause_list", now)
    return result


def handle(db, key, body, stamp, now):
    states = _saved(db, key)
    binding = [stamp, {k: body[k] for k in BINDING}]
    action = body["action"]
    if action != "library":
        channel, issued = body["channel"], body["issued"]
        if (not isinstance(channel, str) or channel not in states or type(issued) is not int
                or not 0 <= now - issued < 90):
            raise ValueError(STALE)
        state = states[channel]
        if body["review"] != _proof(binding, channel, state, action, issued):
            raise ValueError(STALE)
        replacement = {**state, "blocked": True} if action == "pause_list" else {}
        # A tombstone preserves replay protection, including against pre-adoption reviews.
        sections.save(db, key, state["rule"], replacement, None)
        states = _saved(db, key)
    return {"issued": now, "items": [_item(binding, channel, state, now) for channel, state in states.items()]}

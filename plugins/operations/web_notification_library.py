"""Revoke lessons held by this account even after the original website layout disappears."""

import json

from . import web_lessons, web_notification_sections as sections
from .web_lesson_library import LessonLibrary

RULES = LessonLibrary(
    "notification-library", "pause_list", "erase_list", "restore_list", "栏目或当前账号已变化，请重新查看已学栏目"
)


def _saved(db, key):
    rows = db.execute(
        "SELECT channel,data FROM directory.web_notification_sections WHERE "
        + web_lessons.KEY
        + " ORDER BY channel",
        key,
    )
    result = {channel: json.loads(raw) for channel, raw in rows if channel in sections.CHANNELS}
    old = db.execute(
        "SELECT data FROM directory.web_notification_lessons WHERE " + web_lessons.KEY, key
    ).fetchone()
    if old:
        result["legacy"] = json.loads(old[0])
    return {
        channel: state
        for channel, state in result.items()
        if "rule" in state and state["rule"].get("channel", "legacy") == channel
    }


def _restricted(db, key, states):
    # Never revive the single-list protocol over scoped sections, or replace
    # one section while another client still owns an active single-list lesson.
    if "legacy" not in states or not db.execute(
        "SELECT 1 FROM directory.web_notification_sections WHERE " + web_lessons.KEY, key
    ).fetchone():
        return ()
    return ("legacy",) if states["legacy"].get("blocked") else tuple(states)


def handle(db, key, body, stamp, now):
    states = _saved(db, key)
    if body["action"] != "library":
        replacement = RULES.change(body, stamp, states, now, restricted=_restricted(db, key, states))
        rule = states[body["channel"]]["rule"]
        sections.save(db, key, rule, replacement, None)
        states = _saved(db, key)
    return RULES.catalog(body, stamp, states, now, restricted=_restricted(db, key, states))

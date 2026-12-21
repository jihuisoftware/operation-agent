"""Bounded counters per search rule. Never retain keywords, IDs or failure text."""
import json
import time

from .execution.endpoints import current_window

MODES = ("trial", "search")
TERMINAL = ("success", "failed", "paused", "blocked", "unknown", "takeover")
STOP_REASONS = ("paused", "failed", "blocked", "unknown")
TRIAL_ISSUES = {
    "no_results": "试跑没有找到结果，请换一个常见词",
    "same_results": "试跑结果与第一次相同，请换一个含义不同的词",
}


def complete(lesson, outcome, *, empty=False):
    """Consume the only pending attempt, even on interruption or supersession."""
    pending = lesson.pop("pending", {})
    if pending.get("scheduled") and pending["scheduled"] == lesson.get("booking", {}).get("id"):
        lesson["booking"]["state"] = outcome
        if outcome != "success":
            from .search_series import clear
            clear(lesson["booking"])
    mode = pending.get("mode")
    if mode not in MODES:
        # Discovery and attempts admitted before counters existed are unmeasured.
        return
    counts = lesson.setdefault("quality", {}).setdefault(mode, {})
    if mode == "trial":
        if outcome in TRIAL_ISSUES:
            # A rejected observation is one failed attempt, with a narrower
            # diagnostic. It is neither a new attempt nor a successful empty page.
            lesson["trial_issue"] = outcome
            counts[outcome] = counts.get(outcome, 0) + 1
            outcome = "failed"
        elif outcome == "success":
            lesson.pop("trial_issue", None)
    counts[outcome] = counts.get(outcome, 0) + 1
    if empty:
        counts["empty"] = counts.get("empty", 0) + 1


def live_lease(store, db):
    """One account can have only one active window, independent of topic count."""
    row = db.execute("""SELECT topic_id, worker, command_id FROM directory.account_leases
                        WHERE account_id=? AND expires>?""", (store.scope["account"], time.time())).fetchone()
    if not row:
        return None
    try:
        window = current_window(store, db, row["worker"])
    except ValueError:
        return None
    return row["topic_id"], row["command_id"], window


def owns(lease, topic, pending):
    return lease == (topic, pending["id"], pending["window"])


def project(lesson, *, topic=None, lease=None):
    """Calculate an in-flight or lost observation without writing on a catalog read."""
    totals = {}
    pending = lesson.get("pending", {})
    for mode in MODES:
        stored = lesson.get("quality", {}).get(mode, {})
        counts = {name: stored.get(name, 0) for name in (*TERMINAL, "empty")}
        if mode == "trial":
            counts.update({name: stored[name] for name in TRIAL_ISSUES if stored.get(name)})
        counts["running"] = 0
        if pending.get("mode") == mode:
            counts["running" if owns(lease, topic, pending) else "unknown"] += 1
        # An explicit empty page is a subset of successful one-off searches.
        counts["started"] = sum(counts[name] for name in TERMINAL) + counts["running"]
        if counts["started"]:
            totals[mode] = counts
    return {"quality": totals} if totals else {}


def takeover(store, db, account):
    """Called in the same transaction as a confirmed account takeover, before suspension."""
    row = db.execute(
        """SELECT l.topic, l.site, l.data, a.command_id
           FROM directory.account_leases a JOIN directory.search_lessons l
           ON l.topic=a.topic_id AND l.account=a.account_id
           WHERE a.account_id=? AND a.command_id=json_extract(l.data,'$.pending.id')""", (account,)
    ).fetchone()
    if not row:
        return
    lesson = json.loads(row["data"])
    valid = owns(live_lease(store, db), row["topic"], lesson["pending"])
    complete(lesson, "takeover" if valid else "unknown")
    db.execute("UPDATE directory.search_lessons SET data=? WHERE topic=? AND account=? AND site=?",
               (json.dumps(lesson), row["topic"], account, row["site"]))
    db.execute("DELETE FROM directory.account_leases WHERE account_id=? AND topic_id=? AND command_id=?",
               (account, row["topic"], row["command_id"]))

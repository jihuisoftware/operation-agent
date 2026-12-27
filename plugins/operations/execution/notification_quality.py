"""Read approval-level notification steps from the owning topic without issuing commands."""
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
import json

from ..interaction.authorization import route
from ..message_review import SOURCES
from ..message_storage import owner, table
from ..messages import handover_revision

FIELDS = ("requested", "attempts", "checks", "claimed", "confirmed", "verified_by_check",
          "queued", "executing", "pending", "absent", "blocked", "cancelled")
REQUESTS = {"execution_requested", "retry_requested", "verify_requested"}
COMMAND_FIELDS = """c.id, c.state, c.worker IS NOT NULL AS claimed,
          json_extract(c.payload,'$.verify_only') AS checking,
          json_extract(c.payload,'$.proposal.actions') AS steps,
          (SELECT json_group_array(key) FROM json_each(c.payload,'$.previously_verified')) AS already_done,
          json_extract(c.payload,'$.day') AS day, json_extract(c.result,'$.submitted') AS submitted,
          CASE WHEN json_type(c.result,'$.not_applied')='array'
               THEN json_extract(c.result,'$.not_applied') END AS not_applied"""


def _commands(store, db, day):
    namespace = "directory" if store.workspace else "main"
    if not db.execute(f"SELECT 1 FROM {namespace}.sqlite_master WHERE name='inbound_messages'").fetchone():
        return ()
    # Only load topics' own approved notifications with a write on the chosen
    # day, plus unresolved notifications from any earlier day. Include all
    # attempts for these messages so later read-only checks can close old work.
    return db.execute(f"""
        SELECT {COMMAND_FIELDS}, m.id AS message, m.kind, m.history, m.status, {handover_revision(store)} AS phone_recheck
        FROM commands c JOIN {table(store)} m ON m.id=json_extract(c.payload,'$.message_id')
        WHERE c.kind='message_review' AND m.topic=? AND m.action_id=''
          AND m.kind IN (SELECT value FROM json_each(?))
          AND (m.status IN ('review_verify','review_queued','review_approved') OR m.id IN (
            SELECT json_extract(payload,'$.message_id') FROM commands
            WHERE kind='message_review' AND json_extract(payload,'$.day')=?))
        ORDER BY m.id,c.rowid""", (owner(store), json.dumps(SOURCES), day))


@dataclass
class Step:
    state: str = "queued"
    attempts: int = 0
    checks: int = 0
    claimed: bool = False
    verified_by_check: bool = False
    since: str = ""
    day: str = ""

    def apply(self, name, command, receipt):
        if self.state == "confirmed":
            return
        if command["checking"]:
            self.checks += 1
            if not receipt:
                return
        else:
            self.attempts += 1
            self.claimed |= bool(command["claimed"])
            self.since = ""
            self.day = command["day"]
        if receipt and receipt.get("evidence", {}).get(name):
            self.state = "confirmed"
            self.verified_by_check = bool(command["checking"])
        elif receipt and receipt.get("retry_available") and name in json.loads(command["not_applied"] or "[]"):
            self.state = "absent"
        elif not command["checking"] and command["submitted"] == 0:
            self.state = "blocked"
        elif command["state"] in ("queued", "running", "cancelled"):
            self.state = "executing" if command["state"] == "running" else command["state"]
        else:
            self.state = "pending"
            self.since = self.since or (receipt or {}).get("at", "")


def _approvals(commands, history):
    approved = False
    requests = []
    receipts = {}
    for event in history:
        kind = event.get("event")
        if kind == "approved":
            approved = True
            if requests:
                yield requests, receipts
            requests, receipts = [], {}
        elif approved and kind in REQUESTS and event.get("command") in commands:
            command = commands[event["command"]]
            if requests or not command["checking"]:
                requests.append(command)
        elif kind == "checked":
            receipts[event.get("command")] = event
    if requests:
        yield requests, receipts


def _steps(requests, receipts):
    steps = {}
    # A handover read can confirm manual work before the first automated write.
    prior = set(json.loads(requests[0]["already_done"]))
    for command in requests:
        for name in json.loads(command["steps"] or "[]"):
            if name not in ("like", "reply", "follow") or name in prior or (command["checking"] and name not in steps):
                continue
            steps.setdefault(name, Step()).apply(name, command, receipts.get(command["id"]))
    return steps


def _observe(group, step):
    group["requested"] += 1
    group[step.state] += 1
    group["attempts"] += step.attempts
    group["checks"] += step.checks
    group["claimed"] += int(step.claimed)
    group["verified_by_check"] += int(step.verified_by_check)
    group["confirmed_claimed"] += int(step.claimed and step.state == "confirmed")


def _pending(summary, step, message, now):
    summary["total"] += 1
    try:
        delay = (now - datetime.fromisoformat(step.since)).total_seconds()
    except (ValueError, TypeError):
        delay = -1
    if delay < 0:
        summary["untimed"] += 1
    elif summary["oldest"] is None or delay > summary["oldest"]["seconds"]:
        summary["oldest"] = {"id": message, "seconds": delay}


def _reopen(db, revision, web_recheck, step):
    if step.state not in {"absent", "blocked", "queued", "cancelled"}:
        return
    if revision:
        row = db.execute("SELECT started FROM directory.phone_controls WHERE revision=?", (revision,)).fetchone()
        step.state = "pending"
        step.since = datetime.fromtimestamp(row[0], UTC).isoformat() if row and row[0] else ""
    elif web_recheck:
        step.state = "pending"
        step.since = web_recheck


def _step_label(name, step, latest, permits):
    if step.state == "confirmed":
        return "confirmed"
    if latest["checking"] and latest["state"] in ("queued", "running"):
        return "checking"
    if step.state == "executing" and permits is not None:
        return "permitted" if name in permits else "preparing"
    return step.state


def latest_request(history):
    for event in reversed(history):
        if event.get("event") in ("approved", "proposal"):
            return None
        if event.get("event") in REQUESTS:
            return event.get("command")
    return None


def _permits(db, latest):
    if latest["checking"] or latest["state"] != "running":
        return None
    # Legacy clients did not bind a permit to a named step.
    rows = db.execute("""SELECT p.operation FROM write_attempts a LEFT JOIN write_permits p ON p.attempt=a.id
                         WHERE a.command_id=?""", (latest["id"],)).fetchall()
    return {entry["operation"] for entry in rows} if rows else None


def progress(store, db, row):
    """Show steps already done by hand without counting them as automated work."""
    from ..message_review import verified_since_approval

    if row["kind"] not in SOURCES or row["action_id"] or row["topic"] != owner(store):
        return {}
    history = json.loads(row["history"])
    key = latest_request(history)
    if not key:
        return {}
    latest = db.execute(f"""SELECT {COMMAND_FIELDS} FROM commands c WHERE c.id=? AND c.kind='message_review'
                            AND json_extract(c.payload,'$.message_id')=? AND json_extract(c.payload,'$.account_id')=?
                            AND json_extract(c.payload,'$.phone_check') IS NULL""",
                        (key, row["id"], row["account"])).fetchone()
    if not latest:
        return {}
    receipt = next((event for event in reversed(history)
                    if event.get("event") == "checked" and event.get("command") == key), None)
    confirmed = verified_since_approval(row)
    permits = _permits(db, latest)
    result = {}
    for name in json.loads(latest["steps"] or "[]"):
        if name not in ("like", "reply", "follow"):
            continue
        if confirmed.get(name):
            result[name] = "confirmed"
            continue
        step = Step(state="pending")
        step.apply(name, latest, receipt)
        if row["phone_recheck"] or history[-1].get("web_recheck_at"):
            result[name] = "pending"
        else:
            result[name] = _step_label(name, step, latest, permits)
    return result


def _awaiting(db, item, history, step):
    _reopen(db, item["phone_recheck"], history[-1].get("web_recheck_at"), step)
    return step.state == "pending" and (item["phone_recheck"] or item["status"] in ("review_verify", "review_queued"))


def outstanding(db, item, history, commands):
    """Only unresolved steps of the latest approval; a read-only probe cannot redate the write."""
    approvals = list(_approvals(commands, history))
    if not approvals:
        return {}
    requests, receipts = approvals[-1]
    return {name: step.day for name, step in _steps(requests, receipts).items()
            if _awaiting(db, item, history, step)}


def report(store, db, day, now):
    groups = {}
    pending = {"total": 0, "oldest": None, "untimed": 0}
    for message, rows in groupby(_commands(store, db, day), key=lambda r: r["message"]):
        commands = {row["id"]: row for row in rows}
        item = next(iter(commands.values()))
        platform, _ = route(item["kind"])
        history = json.loads(item["history"])
        approvals = list(_approvals(commands, history))
        for index, (requests, receipts) in enumerate(approvals):
            for name, step in _steps(requests, receipts).items():
                latest = index == len(approvals) - 1
                awaiting = latest and _awaiting(db, item, history, step)
                if requests[0]["day"] == day:
                    _observe(groups.setdefault((platform, name), Counter()), step)
                if awaiting:
                    _pending(pending, step, message, now)
    return {"pending": pending, "groups": [
        {"platform": platform, "step": name, **{field: counts[field] for field in FIELDS},
         "success_ratio": counts["confirmed_claimed"] / counts["claimed"] if counts["claimed"] else None}
        for (platform, name), counts in sorted(groups.items())
    ]}

"""Cross-day inbox work, counted once per original notification and never dispatched."""

from collections import defaultdict
from datetime import date, datetime
import json
import re

from .. import messages
from ..interaction.authorization import route
from ..message_review import SOURCES
from ..message_storage import owner, table
from ..policy import local_day
from . import notification_quality as quality

STATES = "('site_checking','review_verify','review_queued','review_approved')"
PAGE_SIZE = 25


def available(store, db):
    # This shared table is created by inbox use, not by a dashboard read.
    schema = "directory" if store.workspace else "main"
    if not db.execute(f"PRAGMA {schema}.table_info(inbound_messages)").fetchone():
        return False
    return bool(
        db.execute(
            f"SELECT 1 FROM {table(store)} WHERE topic=? AND status IN {STATES} LIMIT 1",
            (owner(store),),
        ).fetchone()
    )


def _candidates(store, db):
    source, args = messages.account_query(store)
    # Most *closed* messages also have action_id=''. Testing its length keeps
    # the planner on the topic/status index instead of scanning those records.
    return db.execute(
        """SELECT cursor,id,account,kind,history,status,phone_recheck"""
        + source
        + f""" AND topic=? AND status IN {STATES} AND length(action_id)=0
            AND ((status='site_checking' AND kind GLOB 'manual-*:reply') OR kind IN (SELECT value FROM json_each(?)))
            AND (status!='review_approved' OR phone_recheck>0)
            AND coalesce(json_extract(item,'$.debug_id'),'') IN ('',0)""",
        (*args, owner(store), json.dumps(SOURCES)),
    )


def _manual(row, policy, cutoff):
    if not re.fullmatch("manual-[a-f0-9]{32}:reply", row["kind"]):
        return None
    event = next((e for e in reversed(json.loads(row["history"])) if e.get("event") == "site_attempt"), None)
    if not event:
        return None
    try:
        at = datetime.fromisoformat(event["at"])
    except (KeyError, TypeError, ValueError):
        return None
    if not at.tzinfo:
        return None
    day = local_day(policy, at)
    if day < cutoff:
        return _item(row, day, ["reply"], manual=True, checking=False)


def _approval(history):
    for i in range(len(history) - 1, -1, -1):
        if history[i].get("event") == "approved":
            return history[i:]
        if history[i].get("event") == "proposal":
            break
    return []


def _commands(db, plans):
    # Read by command primary key, never scan the full command ledger in a heartbeat.
    keys = [
        event["command"]
        for _, history in plans
        for event in history
        if event.get("event") in quality.REQUESTS and event.get("command")
    ]
    groups = defaultdict(dict)
    if not keys:
        return groups
    for command in db.execute(
        f"""SELECT {quality.COMMAND_FIELDS},
            json_extract(c.payload,'$.message_id') AS message, json_extract(c.payload,'$.account_id') AS principal,
            json_extract(c.payload,'$.platform') AS platform, json_extract(c.payload,'$.source') AS source
        FROM commands c WHERE c.id IN (SELECT value FROM json_each(?))
          AND c.kind='message_review' AND coalesce(json_extract(c.payload,'$.debug_id'),'') IN ('',0)
          AND json_extract(c.payload,'$.phone_check') IS NULL""",
        (json.dumps(keys),),
    ):
        groups[(command["message"], command["principal"], command["platform"], command["source"])][
            command["id"]
        ] = command
    return groups


def _older(value, cutoff):
    try:
        return date.fromisoformat(value).isoformat() == value and value < cutoff
    except (ValueError, TypeError):
        return False


def _approved(db, plans, cutoff):
    commands = _commands(db, plans)
    for row, history in plans:
        owned = commands[(row["id"], row["account"], *route(row["kind"]))]
        last = owned.get(quality.latest_request(history))
        if not last:
            continue
        pending = quality.outstanding(db, row, history, owned)
        older = {step: day for step, day in pending.items() if _older(day, cutoff)}
        if older:
            checking = bool(last["checking"] and last["state"] in ("queued", "running"))
            yield _item(row, min(older.values()), list(older), manual=False, checking=checking)


def _item(row, day, steps, *, manual, checking):
    platform, source = route(row["kind"])
    return dict(
        id=row["id"],
        cursor=row["cursor"],
        day=day,
        platform=platform,
        source=source,
        steps=steps,
        manual=manual,
        checking=checking,
    )


def backlog(store, db, policy, day, before=None):
    if not available(store, db):
        return None
    items = []
    plans = []
    for row in _candidates(store, db):
        if row["status"] == "site_checking":
            if item := _manual(row, policy, day):
                items.append(item)
        elif row["kind"] in SOURCES:
            plans.append((row, _approval(json.loads(row["history"]))))
    manual = len(items)
    items.extend(_approved(db, plans, day))
    if not items:
        return None
    result = dict(
        total=len(items), manual=manual, approved=len(items) - manual, oldest_day=min(r["day"] for r in items)
    )
    if before is not None:
        rows = sorted(
            (r for r in items if not before or r["cursor"] < before), key=lambda r: r["cursor"], reverse=True
        )
        result.update(
            items=rows[:PAGE_SIZE], next=rows[PAGE_SIZE - 1]["cursor"] if len(rows) > PAGE_SIZE else None
        )
    return result

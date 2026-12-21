"""Move anonymous phone milestones and report supplements, never an executable inbox."""
from datetime import date, datetime
from itertools import groupby
import json

from .execution import phone_quality
from .operator_memory import identity

INVALID = "手机协作统计与迁移记录不一致，请使用完整备份"
SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_phone_history(
 business TEXT NOT NULL,topic TEXT NOT NULL,link TEXT,steps TEXT NOT NULL,
 UNIQUE(business,link),
 FOREIGN KEY(business,link) REFERENCES transfer_effects(business,id));
CREATE INDEX IF NOT EXISTS transfer_phone_topic ON transfer_phone_history(business,topic);
"""


def _reports(objects):
    return (row for row in objects if row["kind"] == "report")


def _carry(db, objects):
    # Local events.id is meaningless in a fresh topic database. Carry only the
    # totals past each immutable snapshot and start its new local cursor at zero.
    for row in _reports(objects):
        data = row["data"]
        if "phone_receipt_cursor" in data:
            total, verified = phone_quality.receipt_counts(db, data)
            data["phone_receipt_cursor"] = 0
            if total:
                data["phone_receipt_prior"] = [total, verified]


def _check(business, topic, groups, effects, objects):
    receipts = [(row["id"], row["data"]["phone_receipt_prior"]) for row in _reports(objects)
                if "phone_receipt_prior" in row["data"]]
    linked = {item["effect"] for item in groups if item["effect"]}
    records = [row for row in effects if row["id"] in linked]
    return identity(business, topic, groups, records, receipts)


def capture(directory, db, scope, policy, objects, effects, phones):
    groups = [dict(effect=row[0] or "", steps=json.loads(row[1])) for row in directory.execute(
        "SELECT link,steps FROM transfer_phone_history WHERE business=? AND topic=? ORDER BY rowid",
        (scope["business_id"], scope["id"]))]
    rows = phone_quality.events(directory, scope["id"], attached=False)
    for message, records in groupby(rows, key=lambda r: r["id"]):
        # Later comparison events can repeat the display flag to preserve a cooldown.
        # Only the original preview receipt counts as a display.
        steps = [[row["action"], phone_quality.event_day(row, policy),
                  row["action"] == "phone_preview" and bool(row["displayed"])] for row in records]
        groups.append({"steps": steps, "effect": phones.pop(message, "")})
    if phones:
        raise ValueError(INVALID)
    _carry(db, objects)
    if not groups:
        return {}
    check = _check(scope["business_id"], scope["id"], groups, effects, objects)
    return {"phone_activity": dict(groups=groups, check=check)}


def _valid_step(step):
    if not isinstance(step, list) or len(step) != 3:
        return False
    name, day, shown = step
    return (name in phone_quality.EVENTS and type(shown) is bool and (not shown or name == "phone_preview")
            and isinstance(day, str) and (not day or date.fromisoformat(day).isoformat() == day))


def _verify_group(group, effects):
    if (not isinstance(group, dict) or set(group) != {"effect", "steps"} or not isinstance(group["effect"], str)
            or not isinstance(group["steps"], list) or not group["steps"]
            or not all(map(_valid_step, group["steps"]))):
        raise ValueError(INVALID)
    last = group["steps"][-1][0]
    if last == "phone_returned":
        if group["effect"]:
            raise ValueError(INVALID)
        return
    row = effects.pop(group["effect"], None)
    if not row or not row["effect"] or row["operation"] != "reply":
        raise ValueError(INVALID)
    if last in ("phone_reply", "phone_reply_verified"):
        if row["state"] != "applied" or row["reviewed"]:
            raise ValueError(INVALID)
    elif row["state"] == "pending":
        if row["reviewed"]:
            raise ValueError(INVALID)
    elif not datetime.fromisoformat(row["reviewed"]).tzinfo:
        raise ValueError(INVALID)


def _verify_reports(topic, archive):
    for row in _reports(topic["objects"]):
        data = row["data"]
        if "phone_receipt_prior" not in data:
            continue
        pair = data["phone_receipt_prior"]
        if (not archive or data.get("phone_receipt_cursor") != 0 or not isinstance(pair, list)
                or len(pair) != 2 or any(type(n) is not int for n in pair)
                or not 0 <= pair[1] <= pair[0] <= len(archive["groups"])):
            raise ValueError(INVALID)


def verify(business, topic, schema):
    archive = topic.get("phone_activity")
    try:
        _verify_reports(topic, archive)
        if "phone_activity" not in topic:
            return
        if (schema != 6 or not isinstance(archive, dict) or set(archive) != {"groups", "check"}
                or not isinstance(archive["groups"], list) or not archive["groups"]):
            raise ValueError(INVALID)
        effects = {row["id"]: row for row in topic["effects"]}
        for group in archive["groups"]:
            _verify_group(group, effects)
        if archive["check"] != _check(business, topic["id"], archive["groups"], topic["effects"], topic["objects"]):
            raise ValueError(INVALID)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(INVALID) from exc


def install(db, business, topic):
    from .store import encoded

    for group in topic.get("phone_activity", {}).get("groups", []):
        db.execute("INSERT INTO transfer_phone_history VALUES(?,?,?,?)",
                   (business, topic["id"], group["effect"] or None, encoded(group["steps"])))


def check_directory(db):
    columns = {row[1] for row in db.execute("PRAGMA main.table_info(transfer_phone_history)")}
    if not {"business", "topic", "link", "steps"} <= columns or not db.execute(
            "SELECT 1 FROM transfer_phone_history LIMIT 1").fetchone():
        raise ValueError(INVALID)
    if db.execute("""SELECT 1 FROM transfer_phone_history h LEFT JOIN transfer_effects e
                   ON e.business=h.business AND e.topic=h.topic AND e.id=h.link AND e.operation='reply'
                   WHERE h.link IS NOT NULL AND e.id IS NULL LIMIT 1""").fetchone():
        raise ValueError(INVALID)

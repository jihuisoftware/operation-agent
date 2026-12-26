"""Durable provenance for artifacts and events produced by an operations run."""
import json


def annotate(store, data):
    result = dict(data)
    for key, value in (('run_id', store.current_run_id), ('manual_run_id', store.manual_run_id),
                       ('debug_id', getattr(store, 'debug_id', None))):
        if value:
            result.setdefault(key, value)
    return result


def runs_for_batch(db, day, batch):
    rows = [dict(row) for row in db.execute("SELECT * FROM runs WHERE day=? AND stage!='report' ORDER BY started", (day,))]
    if not batch:
        return rows
    slot = batch if batch.startswith('debug:') else 'manual:' + batch
    # Request IDs may contain underscores, so SQL LIKE would include other batches.
    return [row for row in rows if row['slot'] == slot or row['slot'].startswith(slot + ':')]


def belongs(data, batch, run_ids):
    return not batch or data.get('debug_id') == batch or data.get('manual_run_id') == batch or data.get('run_id') in run_ids


def unfinished(row):
    # Lease recovery records an interruption without inventing an end time.
    # Reservations still determine whether its actual spend is known.
    return row["state"] == "running" or (not row["ended"] and row["state"] != "interrupted")


class ReportScope:
    def __init__(self, store, day):
        self.store, self.day, self.batch = store, day, store.manual_run_id
        with store.connection() as db:
            self.runs = runs_for_batch(db, day, self.batch)
            self.run_ids = {row['id'] for row in self.runs}
            # Images are stamped on the actual generation day. A delayed job or
            # midnight completion belongs to the original run in both reports.
            self.events = [dict(row) for row in db.execute(
                """SELECT e.* FROM events e LEFT JOIN runs r
                   ON e.kind IN ('image_call','image_usage') AND r.id=json_extract(e.data,'$.run_id')
                   WHERE coalesce(r.day,json_extract(e.data,'$.day'))=?
                   OR (? IS NOT NULL AND r.day IS NULL AND json_extract(e.data,'$.day') IS NULL)
                   ORDER BY e.id""", (day, self.batch))
                if belongs(json.loads(row['data']), self.batch, self.run_ids)]
            self.actions = [dict(row) for row in db.execute('SELECT * FROM actions WHERE day=? ORDER BY created', (day,))
                            if belongs(json.loads(row['data']), self.batch, self.run_ids)]

    def objects(self, kind):
        return [row for row in self.store.objects(kind, self.day) if belongs(row, self.batch, self.run_ids)]


CALL_KINDS = ("model_call", "agent_followups", "usage", "image_call", "image_usage")
CALL_FILTER = "kind IN " + str(CALL_KINDS)
CALL_INDEX = f"""
CREATE INDEX IF NOT EXISTS runs_by_stage_slot ON runs(stage,slot);
CREATE INDEX IF NOT EXISTS events_run_calls ON events(json_extract(data,'$.run_id'),id)
WHERE {CALL_FILTER};
CREATE INDEX IF NOT EXISTS events_model_claims ON events(json_extract(data,'$.budget_id'))
WHERE kind='model_call';
CREATE INDEX IF NOT EXISTS events_agent_turns ON events(json_extract(data,'$.run_id'),id)
WHERE kind IN ('agent_turn','writing_output_error');
CREATE INDEX IF NOT EXISTS events_run_output_errors ON events(json_extract(data,'$.run_id'))
WHERE kind IN ('model_output_error','writing_output_error');
"""


def model_role(kind, role):
    from .agent_tools import ROLES

    if kind.startswith("image_"):
        return "image"
    return role if isinstance(role, str) and (role in ROLES or role == "cover") else "other"


def _activity(records):
    from collections import Counter

    roles = Counter()
    balance = Counter()
    exempt = followups = 0
    for kind, run, role, count, free in records:
        family = "image" if kind.startswith("image_") else "other"
        if kind.endswith("usage"):
            balance[run, family] += 1
            continue
        if kind == "agent_followups":
            followups += count
        else:
            balance[run, family] -= 1
            count = 1
        roles[model_role(kind, role)] += count
        if free:
            exempt += count
    # Legacy callers sometimes wrote a usage receipt only. Never offset it
    # against a failed request from a different run or a different model family.
    for (_, family), excess in balance.items():
        if excess > 0:
            roles[family] += excess
    return {"roles": dict(roles), "followups": followups, "exempt": exempt}


def daily_activity(db, day):
    # Keep the overview projection small. No prompts, usage payloads or costs.
    rows = db.execute("""SELECT e.kind,json_extract(e.data,'$.run_id'),json_extract(e.data,'$.role'),
                     json_extract(e.data,'$.count'),json_extract(e.data,'$.quota_exempt')
                 FROM events e LEFT JOIN runs r
                   ON e.kind IN ('image_call','image_usage') AND r.id=json_extract(e.data,'$.run_id')
                 WHERE e.kind IN (SELECT value FROM json_each(?))
                   AND coalesce(r.day,json_extract(e.data,'$.day'))=?""", (json.dumps(CALL_KINDS), day))
    return _activity(rows)


def _calls(events):
    for event in events:
        if event["kind"] not in CALL_KINDS:
            continue
        data = json.loads(event["data"])
        yield event["kind"], data.get("run_id"), data.get("role"), data.get("count"), data.get("quota_exempt")


def call_count(events):
    return sum(_activity(_calls(events))["roles"].values())

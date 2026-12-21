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


def call_count(events):
    counts = {}
    followups = 0
    for event in events:
        if event['kind'] == 'agent_followups':
            followups += json.loads(event['data'])['count']
            continue
        families = {'model_call': 'model', 'usage': 'model', 'image_call': 'image', 'image_usage': 'image'}
        if event['kind'] not in families:
            continue
        run = json.loads(event['data']).get('run_id')
        group = counts.setdefault((run, families[event['kind']]), {'model_call': 0, 'usage': 0})
        group['usage' if event['kind'].endswith('usage') else 'model_call'] += 1
    # Failed attempts have no receipt; receipt-only callers still count in their own run.
    return followups + sum(max(group.values()) for group in counts.values())

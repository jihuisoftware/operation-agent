"""Bounded state projections and lightweight worker liveness queries."""
from contextlib import nullcontext
import json
import time
from datetime import UTC, datetime


def objects(store, kind, day=None, *, limit=None, db=None):
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError('读取数量必须为非负整数')
    if kind == 'inbox':
        from .messages import inbox_records
        return inbox_records(store, day, limit)
    with store.connection() if db is None else nullcontext(db) as connection:
        rows = [{**json.loads(row['data']), 'id': row['id'].removeprefix('reference-image:') if kind == 'source_image' else row['id']} for row in connection.execute(
            "SELECT id,data FROM objects WHERE kind=? AND (? IS NULL OR json_extract(data,'$.day')=?) ORDER BY created DESC LIMIT ?",
            (kind, day, day, -1 if limit is None else limit))]

        if store.scope:
            labels = {r[0] for r in connection.execute("SELECT name FROM directory.assistant_aliases WHERE topic_id=?", (store.scope['id'],))}
            if labels:
                current = connection.execute("SELECT name FROM directory.topics WHERE id=?", (store.scope['id'],)).fetchone()[0]
                for item in rows:
                    if item.get('scope_topic') in labels:
                        item.setdefault('original_topic_label',item['scope_topic'])
                        item['scope_topic']=current
        return rows


def worker_status(db):
    from .worker_heartbeat import account_seen, HEARTBEAT_SECONDS
    local = db.execute('SELECT max(seen) FROM workers').fetchone()[0]
    seen = max(local or 0, account_seen(db) or 0) or None
    return {'online': seen is not None and seen > time.time() - HEARTBEAT_SECONDS,
            'last_seen': datetime.fromtimestamp(seen, UTC).isoformat() if seen is not None else None}


def online(store):
    with store.connection() as db:
        return worker_status(db)['online']


def snapshot(store):
    version, policy = store.policy()
    with store.connection() as db:
        tables = {name: [dict(r) for r in db.execute(f'SELECT * FROM {name} ORDER BY rowid DESC LIMIT 100')]
                  for name in ('runs', 'actions', 'events')}
    from .pause_origin import project_runs
    tables['runs'] = project_runs(store, tables['runs'])
    tables['actions'] = [{**a, 'target': json.loads(a['data'])['target']} for a in tables['actions'] if a['kind'] != 'dm']
    if store.scope:
        owner = {'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}
        tables = {name: [{**row, **owner} for row in rows] for name, rows in tables.items()}
    return {'version': version, 'policy': policy, 'online': online(store), **tables,
            **{kind: objects(store, kind, limit=100) for kind in ('source', 'asset', 'content', 'metric', 'report', 'task', 'inbox', 'brief', 'block', 'review')}}

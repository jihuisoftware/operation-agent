"""Bounded web execution history. Never keep a second copy of a page or a prompt."""
import json
import time
from .model_budget_ledger import prefix, topic_id
from .policy import now_iso
from .store import encoded


def start(db, command, method):
    payload = command['payload']
    site = {'weibo_notifications': 'weibo', 'zhihu_notifications': 'zhihu'}.get(
        payload.get('readonly_inventory'), 'zhihu' if payload.get('platform') == 'zhihu' else 'xiaohongshu')
    if payload.get("readonly_inventory") == "site_notifications":
        site = payload["platform"]
    data = dict(command=command['id'], site=site, intent=command['intent'], method=method, started=time.time())
    db.execute("INSERT OR REPLACE INTO objects VALUES (?, 'web_run', ?, ?)",
               ('web-run:' + command['id'], encoded(data), now_iso()))
    db.execute("DELETE FROM objects WHERE kind='web_run' AND rowid NOT IN "
               "(SELECT rowid FROM objects WHERE kind='web_run' ORDER BY rowid DESC LIMIT 300)")


def finish(db, identity):
    db.execute("""UPDATE objects SET data=json_set(data,'$.ended',?) WHERE kind='web_run' AND id=?""",
               (time.time(), 'web-run:' + identity))


def recovery(db, command, method, outcome):
    if method not in ("model", "vision", "memory"):
        return
    db.execute("""UPDATE objects SET data=json_set(data,'$.recovery',json(?))
               WHERE kind='web_run' AND id=?""", (encoded(dict(method=method, outcome=outcome)), 'web-run:' + command))


def record_budget(db, identity, operation):
    db.execute("INSERT INTO objects VALUES (?, 'web_usage', ?, ?)",
               ("web-usage:" + identity, encoded({**operation, 'budget': identity}), now_iso()))
    db.execute("DELETE FROM objects WHERE kind='web_usage' AND rowid NOT IN "
               "(SELECT rowid FROM objects WHERE kind='web_usage' ORDER BY rowid DESC LIMIT 1000)")


def recent(store):
    with store.connection() as db:
        records = db.execute("""SELECT r.data, r.created, c.state, json_extract(c.result,'$.state') AS outcome,
                                json_extract(c.result,'$.error') IS NOT NULL AS failed
                                FROM objects r JOIN commands c ON c.id=json_extract(r.data,'$.command')
                                WHERE r.kind='web_run' ORDER BY r.rowid DESC LIMIT 100""").fetchall()
        usage = db.execute(f"""SELECT w.data, u.tokens, u.state FROM objects w LEFT JOIN
                {prefix(store)}model_budget_usage u ON json_extract(w.data,'$.budget')=u.id AND u.topic_id=?
                WHERE w.kind='web_usage' ORDER BY w.rowid DESC LIMIT 1000""", (topic_id(store),)).fetchall()
    runs = []
    calls = [(json.loads(row["data"]), row['tokens'] if row['state'] == 'confirmed' else None) for row in usage]
    for row in records:
        data = json.loads(row['data'])
        used = [tokens for call, tokens in calls if call.get('command') == data['command']]
        duration = data.get('ended')
        runs.append({'at': row['created'], 'site': data['site'], 'intent': data['intent'], 'method': data['method'],
                     'recovery': data.get('recovery'), 'ms': max(0, round((duration - data['started']) * 1000)) if duration else None,
                     'state': 'failed' if row['failed'] else row['outcome'] or row['state'],
                     'calls': len(used), 'tokens': None if None in used else sum(used)})
    return {'runs': runs, 'calls': len(calls), 'tokens': sum(n for _, n in calls if n is not None),
            'unknown': sum(n is None for _, n in calls)}

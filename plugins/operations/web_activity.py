"""Bounded web execution history. Never keep a second copy of a page or a prompt."""
import json
import time
from .model_budget_ledger import prefix, topic_id
from .policy import now_iso
from .store import encoded


def start(db, command, method, *, store=None):
    payload = command['payload']
    site = {'weibo_notifications': 'weibo', 'zhihu_notifications': 'zhihu'}.get(
        payload.get('readonly_inventory'), 'zhihu' if payload.get('platform') == 'zhihu' else 'xiaohongshu')
    if command["intent"].startswith("site.") or payload.get("readonly_inventory") == "site_notifications":
        site = payload["platform"]
    data = dict(command=command['id'], site=site, intent=command['intent'], method=method, started=time.time())
    if store is not None:
        from .platform_checks import binding
        data["binding"] = binding(store, db, site, payload)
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


def _inbox(row, site):
    if row["platform"] != site or not row["actor"] or row["wrong_account"] or row["invalid_groups"]:
        return "blocked"
    if row["missing"] or row["incomplete"]:
        return "partial"
    return "read"


def _state(row, event, editor):
    intent = event["intent"]
    state = row["outcome"]
    # An uncertain write can also carry an error. Calling it failed invites a repeat.
    if state in ("unknown", "submitted", "blocked", "cancelled", "verification", "logged_out"):
        return state
    if row["failed"] or state == "failed":
        return "failed"
    if intent == "site.editor.inspect" and state == "confirmed":
        return editor if editor in ("ready", "entry") else "blocked"
    if intent == "notifications.read" and row["has_groups"]:
        return _inbox(row, event["site"])
    if state in ("confirmed", "published", "measured", "logged_in"):
        return state
    return row["state"]


def history(db):
    from .site_inspection import RESULTS

    records = db.execute("""SELECT r.data, r.created, c.state,
        json_extract(c.result,'$.state') AS outcome,
        json_extract(c.result,'$.editor') AS editor,
        json_extract(c.result,'$.error') IS NOT NULL AS failed,
        json_type(c.result,'$.groups')='object' AS has_groups,
        json_extract(c.result,'$.notification_platform') AS platform,
        json_extract(c.result,'$.platform_identity') AS actor,
        nullif(coalesce(json_extract(c.payload,'$.expected_identity'),json_extract(c.payload,'$.expected_uid')), '')
            != json_extract(c.result,'$.platform_identity') AS wrong_account,
        (NOT EXISTS(SELECT 1 FROM json_each(c.result,'$.groups')) OR EXISTS(
            SELECT 1 FROM json_each(c.result,'$.groups') g WHERE g.type!='array'
            OR g.key NOT IN (SELECT value FROM json_each(c.payload,'$.notification_sources')))) AS invalid_groups,
        json_array_length(c.result,'$.missing')>0 AS missing,
        EXISTS(SELECT value FROM json_each(c.payload,'$.notification_sources')
               EXCEPT SELECT key FROM json_each(c.result,'$.groups') WHERE type='array') AS incomplete
        FROM objects r JOIN commands c ON c.id=json_extract(r.data,'$.command')
        WHERE r.kind='web_run' ORDER BY r.rowid DESC LIMIT 100""")
    for row in records:
        event = json.loads(row["data"])
        editor = row["editor"] if event["intent"] == "site.editor.inspect" else None
        receipt = dict(at=row["created"], intent=event["intent"], state=_state(row, event, editor))
        if editor in RESULTS:
            receipt["editor"] = editor
        yield event, receipt


def recent(store):
    with store.connection() as db:
        records = list(history(db))
        usage = db.execute(f"""SELECT w.data, u.tokens, u.state FROM objects w LEFT JOIN
                {prefix(store)}model_budget_usage u ON json_extract(w.data,'$.budget')=u.id AND u.topic_id=?
                WHERE w.kind='web_usage' ORDER BY w.rowid DESC LIMIT 1000""", (topic_id(store),)).fetchall()
    runs = []
    calls = [(json.loads(row["data"]), row['tokens'] if row['state'] == 'confirmed' else None) for row in usage]
    for data, receipt in records:
        used = [tokens for call, tokens in calls if call.get('command') == data['command']]
        duration = data.get('ended')
        runs.append({**receipt, 'site': data['site'], 'method': data['method'],
                     'recovery': data.get('recovery'), 'ms': max(0, round((duration - data['started']) * 1000)) if duration else None,
                     'calls': len(used), 'tokens': None if None in used else sum(used)})
    return {'runs': runs, 'calls': len(calls), 'tokens': sum(n for _, n in calls if n is not None),
            'unknown': sum(n is None for _, n in calls)}

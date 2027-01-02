"""Keep a late publish receipt without reviving execution or overriding a later decision."""
import json


def recover(db, identity, worker, result):
    if result.get("state") == "confirmed":
        from .execution.comment_receipts import recover as comment
        return comment(db, identity, worker, result)
    if result.get('state') not in {'submitted', 'published'}:
        return None
    row = db.execute("""SELECT * FROM commands WHERE id=? AND worker=? AND kind='publish'
                     AND (state='unknown' OR (state='done' AND json_extract(result,'$.state')='unknown'
                     AND (EXISTS(SELECT 1 FROM write_attempts a JOIN write_permits p ON p.attempt=a.id
                                 WHERE a.command_id=commands.id)
                          OR EXISTS(SELECT 1 FROM legacy_write_claims l
                                    WHERE l.command_id=commands.id AND l.consumed>0))))""", (identity, worker)).fetchone()
    if not row or not row['action_id']:
        return None
    action = db.execute("SELECT * FROM actions WHERE id=? AND state='unknown'", (row['action_id'],)).fetchone()
    latest = db.execute('SELECT id FROM commands WHERE action_id=? ORDER BY rowid DESC LIMIT 1', (row['action_id'],)).fetchone()
    if not action or latest[0] != identity or json.loads(action['result']).get('manual_verification'):
        return None
    if not result.get('publication'):
        result['state'] = 'submitted'
    if result["state"] == "published" and result.get("evidence"):
        from .review_queue import load, save
        tracking = load(db, row["action_id"])
        if tracking:
            db.execute("UPDATE commands SET state='cancelled' WHERE id=? AND kind='verify' AND state='queued'",
                       (tracking.get("command_id"),))
            save(db, row["action_id"], {**tracking, "state": "done", "next_check_at": None, "command_id": None})
    result['late_receipt'] = True
    return row


def replayed(db, identity, worker, result):
    row = db.execute("SELECT kind,payload,result FROM commands WHERE id=? AND worker=? AND state='done'",
                     (identity, worker)).fetchone()
    if not row:
        return False
    previous = json.loads(row["result"])
    if "site_readback_digest" in previous:
        from .execution.intents import intent_of
        from .review_queue import fingerprint

        intent = intent_of(row["kind"], json.loads(row["payload"]))
        if intent and intent.name in ("site.verify", "site.publication.verify", "site.editor.inspect"):
            return previous["site_readback_digest"] == fingerprint(result)
    candidate = dict(result)
    if previous.get('late_receipt'):
        candidate['late_receipt'] = True
        if not candidate.get('publication'):
            candidate['state'] = 'submitted'
    return previous == candidate

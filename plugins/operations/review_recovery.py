"""Recover verification tracking left busy by older runtimes after its command ended."""
import json

from .publication_observations import merge

TIMEOUT = {'state': 'unknown', 'error': '只读核对超时', 'evidence': '等待重新连接后核对'}


def timeout_only(previous, current):
    stamp = current.get('verified_at')
    return bool(stamp and current == {**merge(previous, TIMEOUT, stamp), 'verified_at': stamp, 'verified_by': 'page'})


def reconcile(db, identity):
    from .review_queue import accept, load, save
    tracking = load(db, identity)
    if tracking.get('state') not in ('checking', 'queued'):
        return
    command = db.execute("SELECT * FROM commands WHERE id=? AND kind='verify' AND state NOT IN ('queued','running')",
                         (tracking.get('command_id'),)).fetchone()
    if not command:
        return
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
        return reconcile(db, identity)
    payload = json.loads(command['payload'])
    if payload.get('verification_action_id') != identity:
        return
    row = db.execute('SELECT state,result FROM actions WHERE id=?', (identity,)).fetchone()
    result = json.loads(command['result'])
    # A timed-out read used to remain claimable. Recover its later negative observation
    # only when that exact timeout is the sole intervening change to the action.
    if (row and row['state'] in ('submitted', 'unknown') and command['state'] == 'done'
            and result.get('error_code') == 'PUBLICATION_NOT_VISIBLE' and result.get('state') in ('submitted','unknown')
            and timeout_only(payload.get('previous_result') or {}, json.loads(row['result']))):
        finished = db.execute("SELECT at FROM events WHERE kind='browser_step' AND json_extract(data,'$.command_id')=? "
                              "AND json_extract(data,'$.name')='execution' AND json_extract(data,'$.phase') IN ('completed','failed') "
                              "ORDER BY id DESC LIMIT 1", (command['id'],)).fetchone()
        if finished:
            accept(db, command, result, recovered_at=finished[0])
            return True
    save(db, identity, {**tracking, 'state': 'needs_attention', 'next_check_at': None})

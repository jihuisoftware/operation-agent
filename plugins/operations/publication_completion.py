"""Settle the original publication after a complete read-only page check."""
import json

from . import content_release, execution_pause, publication_status
from .policy import now_iso
from .store import encoded


def _interrupted_check(db, reason, identity, run_id):
    if (not reason or reason.get('error_code') not in execution_pause.TRANSPORT_ERRORS
            or reason.get('cause_run_id') != run_id or reason.get('inherited')
            or reason.get('dispatch_state') != 'read_only' or reason.get('submitted') is not False):
        return False
    return bool(db.execute(
        """SELECT 1 FROM commands WHERE id=? AND kind='verify'
           AND json_extract(payload,'$.verification_action_id')=? AND json_extract(payload,'$.run_id')=?""",
        (reason.get('cause_command_id'), identity, run_id)).fetchone())


def _close_interruption(store, db, identity, run_id):
    pause = execution_pause.load(store, run_id, db)
    if (not pause or pause['state'] != 'paused' or pause.get('run_id') != run_id
            or not _interrupted_check(db, pause, identity, run_id)):
        return
    pause.update(state='completed', ended=now_iso())
    db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(pause), 'execution-pause:' + run_id))
    # Another command may have replaced the account hold since this run stopped.
    if _interrupted_check(db, execution_pause.block(store, db), identity, run_id):
        execution_pause.clear_block(store, db)


def _pending_release(db, action, run):
    content = action.get('content') or {}
    key = content.get('id')
    release = content_release.load(db, key) if key else None
    if (not release or release['state'] != 'needs_attention' or release.get('content_id') != key
            or (release.get('resumed_run_id') or release.get('run_id')) != run['id']
            or release.get('account_id') != action.get('account_id')
            or release['revision'] != action.get('release_revision') or release['version'] != run['version']
            or release.get('content_revision') != content_release.fingerprint(content)):
        return None
    return release


def settle(store, db, identity):
    """Use the same write transaction as receipt acceptance or release finalization."""
    row = db.execute("SELECT data,result FROM actions WHERE id=? AND kind='publish' AND state='published'",
                     (identity,)).fetchone()
    if not row:
        return
    action, result = json.loads(row['data']), json.loads(row['result'])
    check = result.get('last_check') or {}
    if (result.get('verified_by') != 'page' or result.get('manual_verification') or result.get('error')
            or not check.get('publication') or check['publication'] != result.get('publication')
            or not check.get('evidence') or publication_status.normalize(result).get('state') != 'published'):
        return
    run = db.execute("SELECT * FROM runs WHERE id=? AND stage='publish' AND state='needs_attention'",
                     (action.get('run_id'),)).fetchone()
    release = _pending_release(db, action, run) if run else None
    if not release:
        return
    detail = publication_status.summary(result)
    db.execute("UPDATE runs SET state='completed',detail=? WHERE id=?", (detail, run['id']))
    release.update(state='published', detail=detail)
    db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(release), 'content-release:' + release['content_id']))
    _close_interruption(store, db, identity, run['id'])
    event = {'run_id': run['id'], 'day': run['day'], 'state': 'completed', 'detail': detail,
             'data': {'action_id': identity, 'verified_at': result['verified_at'],
                      'previous_state': run['state'], 'previous_detail': run['detail']}}
    db.execute("INSERT INTO events(at,kind,data) VALUES (?, 'progress', ?)", (now_iso(), encoded(event)))


def settle_release(store, db, content_id, run_id):
    # A fast check can finish before the publisher saves its initial pending receipt.
    row = db.execute("""SELECT id FROM actions WHERE kind='publish' AND state='published'
                        AND json_extract(data,'$.content.id')=? AND json_extract(data,'$.run_id')=?""",
                     (content_id, run_id)).fetchone()
    if row:
        settle(store, db, row['id'])

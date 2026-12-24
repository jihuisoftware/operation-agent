"""Resume the original reviewed slot, never the next available manuscript."""
from datetime import datetime
import json

from . import content_release, execution_pause, publication_attempts
from .policy import local_day


def _slot(data):
    return (data.get('slot') or '').split(':resume:', 1)[0]


def bound_release(db, data):
    if not data or data.get('stage') != 'publish' or not _slot(data).startswith('content-release:'):
        return None
    content_id, _, revision = _slot(data).removeprefix('content-release:').rpartition(':')
    release = content_release.load(db, content_id)
    if (not release or release['state'] != 'paused' or release.get('run_id') != data['id']
            or str(release['revision']) != revision or release['version'] != data['version']
            or release['content_id'] != content_id):
        raise ValueError('原稿件排期已变更，不能用其他稿件继续发布')
    return release


def for_resume(store):
    key = getattr(store, 'resume_key', None)
    if not key:
        return None
    with store.connection() as db:
        return bound_release(db, execution_pause.load(store, key, db))


def finish(store, db, data, result):
    if data.get('stage') != 'publish' or not _slot(data).startswith('content-release:'):
        return
    steps = result.get('attempt_steps') or []
    if not steps:
        return
    step = steps[-1]
    # A late result cannot overwrite a cancellation or a newer approval.
    state = 'published' if step['state'] == 'completed' else 'needs_attention'
    updated = db.execute("""UPDATE objects SET data=json_set(data,'$.state',?,'$.detail',?,'$.resumed_run_id',?)
                            WHERE kind='content_release' AND json_extract(data,'$.state')='paused'
                            AND json_extract(data,'$.run_id')=? AND id||':'||json_extract(data,'$.revision')=?
                            RETURNING json_extract(data,'$.content_id')""",
                         (state, step['detail'], step['id'], data['id'], _slot(data))).fetchone()
    if updated and state == 'needs_attention':
        from .publication_completion import settle_release
        settle_release(store, db, updated[0], step['id'])


def _unsent(db, pause, release):
    command = db.execute('SELECT * FROM commands WHERE id=?', (pause.get('cause_command_id'),)).fetchone()
    if not command or command['state'] not in ('done', 'interrupted'):
        return False
    payload, result = json.loads(command['payload']), json.loads(command['result'])
    if (payload.get('run_id') != pause['id'] or result.get('state') != 'blocked'
            or result.get('error_code') not in execution_pause.TRANSPORT_ERRORS or result.get('login_signal') == 'mismatch'
            or not publication_attempts.unsent_receipt(result) or not publication_attempts.command_unsent(db, command)):
        return False
    actions = db.execute("""SELECT * FROM actions WHERE kind='publish' AND
        (json_extract(data,'$.run_id')=? OR json_extract(data,'$.content.id')=?)""",
        (pause['id'], release['content_id'])).fetchall()
    if command['kind'] == 'account':
        return not actions and not command['action_id'] and payload.get('resume_probe') is True
    if command['kind'] != 'publish' or len(actions) != 1:
        return False
    row = actions[0]
    action = json.loads(row['data'])
    return (row['id'] == command['action_id'] and row['state'] == 'blocked'
            and action.get('run_id') == pause['id'] and action['content']['id'] == release['content_id']
            and action.get('release_revision') == release['revision']
            and publication_attempts.unsent_receipt(json.loads(row['result']))
            and publication_attempts.unsubmitted(db, dict(row)))


def _authorized(store, db, pause, release, policy, automatic):
    from .business_run import active
    from .operator_targets import check_target
    from .web_control import block_reason
    if not active(store, db) or block_reason(db, include_hold=automatic):
        return False
    if automatic and execution_pause.dispatch_block(store, db):
        return False
    if store.workspace:
        task = db.execute("""SELECT * FROM operator_tasks WHERE epoch=? AND day=? AND stage='publish'
                           AND slot=? AND policy_version=? AND state='ready'""",
                          (store.scope['run_epoch'], pause['day'], _slot(pause), pause['version'])).fetchone()
        if not task or not check_target(store, db, task, 'publish'):
            return False
    content = db.execute("SELECT data FROM objects WHERE id=? AND kind='content'", (release['content_id'],)).fetchone()
    if not content:
        return False
    action = {'kind': 'publish', 'content': {**json.loads(content[0]), 'id': release['content_id']},
              'account_id': release['account_id'], 'release_revision': release['revision']}
    return content_release.authorization(store, db, action, pause['version'], policy)


def check(store, db, data, policy, *, automatic, observed_account=None):
    if data.get("stage") == "publish":
        from .execution.layout_holds import require_available
        require_available(db, "publish")
    release = bound_release(db, data)
    if not release:
        if automatic:
            raise ValueError('未找到原发布排期')
        return
    if observed_account is not None and observed_account != release['account_id']:
        raise ValueError('当前登录账号与原稿件审核账号不一致')
    if not policy['modules']['publish'] or not _authorized(store, db, data, release, policy, automatic):
        raise ValueError('原发布授权已变化或执行窗口不可用，请核对后再继续')
    if automatic and not _unsent(db, data, release):
        raise ValueError('没有原稿尚未提交的完整证据，请手动核对')


def _candidate(store, db, policy, now, version):
    from .execution_resume import validate
    from .automatic_schedule import capacity
    from .account_calendar import quota_available
    day = local_day(policy, now)
    rows = db.execute("""SELECT p.data FROM objects p JOIN runs r ON r.id=json_extract(p.data,'$.id')
        WHERE p.kind='execution_pause' AND r.state='paused' AND r.day=? AND r.version=? AND r.stage='publish'
        AND r.slot LIKE 'content-release:%' AND r.slot=json_extract(p.data,'$.slot')
        AND json_extract(p.data,'$.state')='paused'
        AND NOT EXISTS (SELECT 1 FROM objects a WHERE a.kind='execution_resume' AND json_extract(a.data,'$.id')=r.id)
        ORDER BY r.started""", (day, version))
    for row in rows:
        pause = json.loads(row[0])
        if (pause.get('error_code') not in execution_pause.TRANSPORT_ERRORS or pause.get('inherited')
                or not publication_attempts.unsent_receipt(pause) or pause.get('attempt') != 0
                or (now - datetime.fromisoformat(pause['paused_at'])).total_seconds() < 30):
            continue
        try:
            validate(store, pause, {'expected_revision': pause['revision']}, db)
            check(store, db, pause, policy, automatic=True)
        except ValueError:
            continue
        if not db.execute("SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.run_id')=?",
                          (pause['id'],)).fetchone():
            if capacity(store, policy, day, db, at=now) <= 0 or not quota_available(store, db, policy, now):
                continue
        return pause
    return None


def retry_due(store, policy, now, version):
    """Use the tick's existing lease and the ordinary idempotent resume journal."""
    from .daily_tasks import period
    from .runtime_resume import resume_locked
    from .outcomes import StageSkipped
    if not policy['modules']['publish'] or not period(policy, now)[1] or not store.online():
        return False
    if policy['deadline'] and local_day(policy, now) > policy['deadline'][:10]:
        return False
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        pause = _candidate(store, db, policy, now, version)
    if not pause:
        return False
    body = {'expected_revision': pause['revision'], 'request_id': 'auto-publication-' + str(pause['revision'])}
    try:
        result = resume_locked(store, pause['id'], body, automatic=True)
        detail = result.get('detail', result['state'])
    except (ValueError, execution_pause.ExecutionPaused, StageSkipped) as exc:
        detail = str(exc)
    store.event('publication_recovery', {'run_id': pause['id'], 'detail': detail})
    return True

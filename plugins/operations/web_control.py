"""Manual takeover is a renewable window lease, not a permanent account flag."""
from datetime import datetime
import json
import time

from . import phone_control

HOLD_TTL = 15


def account_state(db, account, prefix='directory.', *, cleanup=True):
    if phone_control.held(db, account, prefix):
        return {'held': True, 'worker': None, 'phone': True, 'conflict': ''}
    cutoff = time.time() - HOLD_TTL
    if cleanup:
        db.execute(f'DELETE FROM {prefix}account_holds WHERE account_id=? AND seen<=?', (account, cutoff))
        db.execute(f'UPDATE {prefix}accounts SET held=0 WHERE id=? AND held!=0 AND NOT EXISTS '
                   f'(SELECT 1 FROM {prefix}account_holds WHERE account_id=?)', (account, account))
    row = db.execute(f'SELECT a.held,a.conflict,h.worker FROM {prefix}accounts a '
                     f'LEFT JOIN {prefix}account_holds h ON h.account_id=a.id AND h.seen>? '
                     'WHERE a.id=?', (cutoff, account)).fetchone()
    return {'held': bool(row['held'] and row['worker']), 'worker': row['worker'], 'conflict': row['conflict']}


def _view(state, worker):
    if state.get('phone'):
        return {'held': True, 'owned': False, 'phone': True}
    return {'held': state['held'], 'owned': state['held'] and state['worker'] == worker}


def account_heartbeat(db, account, worker, takeover=None, prefix='directory.'):
    if takeover is not False:
        db.execute(f'UPDATE {prefix}account_holds SET seen=? WHERE account_id=? AND worker=? AND seen>?',
                   (time.time(), account, worker, time.time() - HOLD_TTL))
    state = account_state(db, account, prefix)
    return _view(state, worker)


def account_takeover(db, account, worker, active, prefix='directory.'):
    state = account_state(db, account, prefix)
    if state.get('phone'):
        raise ValueError(phone_control.BLOCKED)
    if state['held'] and state['worker'] != worker:
        raise ValueError('另一执行窗口正在人工接管，请在该窗口结束接管')
    if active and not state['held']:
        from .message_review import web_takeover
        web_takeover(db, account, prefix)
    db.execute(f'UPDATE {prefix}accounts SET held=? WHERE id=?', (int(active), account))
    if active:
        from .execution.endpoints import suspend
        suspend(db, account, prefix)
        db.execute(f'INSERT OR REPLACE INTO {prefix}account_holds VALUES (?,?,?)', (account, worker, time.time()))
    else:
        db.execute(f'DELETE FROM {prefix}account_holds WHERE account_id=?', (account,))


def legacy_holds(db):
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    valid = []
    for row in db.execute("SELECT id,data,created FROM objects WHERE kind='web_hold'").fetchall():
        data = json.loads(row['data'])
        seen = data.get('seen')
        if seen is None:
            worker = db.execute('SELECT seen FROM workers WHERE id=?', (data['worker'],)).fetchone()
            seen = max(datetime.fromisoformat(row['created']).timestamp(), worker[0] if worker else 0)
        if data.get('active') and seen > time.time() - HOLD_TTL:
            valid.append((row['id'], data))
        else:
            db.execute('DELETE FROM objects WHERE id=?', (row['id'],))
    return valid


def scope_account(store, db):
    return db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]


def revision(store, db):
    from .session_authority import revision as current
    return current(db, "web_takeover", scope_account(store, db)) if store.workspace else 0


def stamp(store, db, payload):
    generation = revision(store, db)
    if generation or "web_revision" in payload:
        return {**payload, "web_revision": generation}
    return payload


def interruption(store, db, payload, *, writing=False):
    if phone_control.stale(store, db, payload):
        reason = phone_control.CHANGED if writing else phone_control.READ_CHANGED
        return reason, "PHONE_TAKEOVER"
    generation = payload.get("web_revision", 0)
    if type(generation) is not int or generation != revision(store, db):
        return "网页曾由用户接管，原任务已失效，请先核对后再继续", "WEB_TAKEOVER"
    return None


def heartbeat(store, db, worker, takeover=None):
    if store.workspace:
        return account_heartbeat(db, scope_account(store, db), worker, takeover)
    holds = legacy_holds(db)
    for identity, data in holds:
        if data['worker'] == worker and takeover is not False:
            db.execute('UPDATE objects SET data=? WHERE id=?', (json.dumps({**data, 'seen': time.time()}), identity))
    return {'held': bool(holds), 'owned': any(data['worker'] == worker for _, data in holds)}


def state(store, db, worker):
    if store.workspace:
        # Read-only lesson checks use a snapshot. The query already excludes expired holds.
        current = account_state(db, scope_account(store, db), cleanup=not db.in_transaction)
        return _view(current, worker)
    holds = legacy_holds(db)
    return {'held': bool(holds), 'owned': any(data['worker'] == worker for _, data in holds)}


def reason_for_account(db, account, prefix='directory.', *, include_hold=True, login_check=False):
    # A caller holding a read snapshot cannot upgrade to a writer during a concurrent heartbeat.
    current = account_state(db, account, prefix, cleanup=not db.in_transaction)
    if current.get('phone'):
        return phone_control.BLOCKED
    if current['conflict'] and not login_check:
        return '账号与已有账号重复，请先处理账号关联'
    return '网页正在人工接管，自动网页操作已暂停' if include_hold and current['held'] else ''


def block_reason(db, *, include_hold=True, login_check=False):
    if any(row[1] == 'directory' for row in db.execute('PRAGMA database_list')):
        account = db.execute('SELECT b.account FROM directory.businesses b JOIN main.ownership o ON o.business_id=b.id').fetchone()
        return reason_for_account(db, account[0], include_hold=include_hold, login_check=login_check) if account else ''
    return '网页正在人工接管，自动网页操作已暂停' if include_hold and legacy_holds(db) else ''


def task_conflict(db):
    """A manual lease can be released at task start; an account identity conflict cannot."""
    return block_reason(db, include_hold=False)


def retry_login_check(kind, payload):
    return kind == 'account' and bool(payload.get('retry_action_id')) and not payload.get('readonly_inventory')


def release_for_task(store, db=None, *, login_check=False):
    """Hand this account back once, at admission; later manual interruptions still win."""
    if db is None:
        with store.connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            return release_for_task(store, connection, login_check=login_check)
    policy = json.loads(db.execute('SELECT data FROM settings WHERE id=1').fetchone()[0])
    if not policy['enabled'] or policy['paused'] or (store.workspace and store.workspace.blocked(store.scope)):
        return
    if store.workspace:
        account = scope_account(store, db)
        control = account_state(db, account)
        if control.get('phone'):
            return
        if control['conflict'] and not login_check:
            return
        if control['held']:
            account_takeover(db, account, control['worker'], False)
    db.execute("DELETE FROM objects WHERE kind='web_hold'")


def validate_intent(value):
    if value is not None and type(value) is not bool:
        raise ValueError('接管心跳必须是布尔值')
    return value

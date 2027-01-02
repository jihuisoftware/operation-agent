"""Shared reservations across isolated topic ledgers, using an attached directory DB."""
import json
import time
import uuid
from datetime import datetime, date
from zoneinfo import ZoneInfo

from .execution import principals


def check_running(store, *, web=False, db=None):
    if not store.workspace:
        return
    if store.workspace.blocked(store.scope):
        raise ValueError('当前业务已暂停，或业务、主题已归档')
    if web:
        from .execution_pause import guard
        guard(store, web=True, db=db)
        from .web_control import reason_for_account
        account = store.workspace.resolve(store.scope['business_id'], store.scope['id'])['account']
        if db is None:
            with store.workspace.connection() as connection:
                reason = reason_for_account(connection, account, prefix='')
        else:
            reason = reason_for_account(db, account)
        if reason:
            raise ValueError(reason)


def budget_day(store, day, limits):
    timezone = ZoneInfo(store.policy()[1]['timezone'])
    at = getattr(store, 'execution_now', None) or datetime.combine(date.fromisoformat(day), datetime.now(timezone).time(), timezone)
    return at.astimezone(ZoneInfo(limits.get('_timezone', 'Asia/Shanghai'))).date().isoformat()

def charge(store, db, day, kind, *, identity=None, account='', payload=None, record_id=None):
    if not store.workspace:
        return
    check_running(store)
    limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    day = budget_day(store, day, limits)
    identity = identity or uuid.uuid4().hex
    if account:
        principals.check(db, account, payload)
    charged = db.execute('SELECT 1 FROM directory.charges WHERE id=?', (identity,)).fetchone()
    if not charged and kind != 'model':
        used = principals.used(db, account, (payload or {}).get("platform", "xiaohongshu"),
                               (payload or {}).get("account_id"), kind, day, origin=(payload or {}).get("origin"))
        from .account_calendar import action_limit
        if used >= action_limit(store, db, kind, limits):
            raise ValueError('达到账号共享额度' if account else '达到 Profile 每日总额度')
    if not charged:
        db.execute('INSERT INTO directory.charges VALUES (?,?,?,?,?,?)', (identity, day, kind, 1, store.scope['id'], account))
    if account:
        principals.record(db, account, store.scope["id"], payload, identity, record_id or identity)


def reserve_action(store, db, action, identity, day):
    if not store.workspace:
        return True
    sync_actions(store, db)
    check_running(store, web=True, db=db)
    from .web_control import scope_account
    account = scope_account(store, db)
    if account != store.scope["account"]:
        raise ValueError("业务关联账号已变化，请刷新后再预留动作")
    registered = db.execute('SELECT identity FROM directory.accounts WHERE id=?', (account,)).fetchone()[0]
    if registered and registered != action['account_id']:
        raise ValueError('实际登录账号与业务关联账号不匹配')
    if action['kind'] == 'publish':
        from .publication_shared import reserve
        return reserve(store, db, action, identity, day, account)
    # A manual rerun is allowed in its owning topic, but cannot duplicate another
    # topic's reply to the same received message or follow candidate.
    from .action_admission import shared_pending
    row = db.execute('SELECT topic_id FROM directory.account_claims WHERE account_id=? AND kind=? AND target=?', (account, action['kind'], action['target'])).fetchone()
    if row and row[0] != store.scope['id']:
        return False
    shared_pending(db, account, action, store.scope, identity)
    db.execute("INSERT INTO directory.account_claims VALUES (?,?,?,?,?) ON CONFLICT(account_id,kind,target) DO UPDATE SET action_id=excluded.action_id WHERE action_id='' AND topic_id=excluded.topic_id", (account, action['kind'], action['target'], store.scope['id'], identity))
    charge(store, db, day, action['kind'], identity=store.scope['id'] + ':' + identity, account=account,
           payload=action, record_id=identity)
    db.execute("INSERT OR IGNORE INTO directory.account_actions VALUES (?,?,?,?,'queued')", (account, store.scope['id'], identity, action['kind']))
    return True


def claim_account(store, db, command, worker):
    if not store.workspace:
        return True
    from .wake_revalidation import is_probe
    if is_probe(command):
        scope = store.workspace.resolve(store.scope['business_id'], store.scope['id'])
        if scope['archived'] or scope['business_archived']:
            return False
    else:
        check_running(store, web=command['kind'] not in {'account', 'verify'}, db=db)
    account = store.workspace.resolve(store.scope['business_id'], store.scope['id'])['account']
    row = db.execute('SELECT * FROM directory.account_leases WHERE account_id=?', (account,)).fetchone()
    if row and row['expires'] > time.time():
        return False
    db.execute('INSERT OR REPLACE INTO directory.account_leases VALUES (?,?,?,?,?)', (account, store.scope['id'], worker, command['id'], command['expires']))
    return True


def release_account(store, db, command, worker):
    if store.workspace:
        db.execute("DELETE FROM directory.principal_leases WHERE topic=? AND command_id=? AND worker=?",
                   (store.scope["id"], command, worker))
        db.execute('DELETE FROM directory.account_leases WHERE topic_id=? AND command_id=? AND worker=?', (store.scope['id'], command, worker))


def sync_actions(store, db):
    if store.workspace:
        db.execute('UPDATE directory.account_actions SET state=(SELECT state FROM main.actions WHERE id=action_id) WHERE topic_id=? AND action_id IN (SELECT id FROM main.actions)', (store.scope['id'],))


def link_account(directory, business, account, *, expected=None):
    from .workspaces import Workspaces
    assert isinstance(directory, Workspaces)
    catalog = directory.catalog()
    if account not in {a['id'] for a in catalog['accounts']}:
        raise ValueError('账号不属于当前 Profile')
    if any(a['id'] == account and a['conflict'] for a in catalog['accounts']):
        raise ValueError('请关联原有账号，或先处理重复登录提示')
    stores = [directory.store(business, topic['id']) for topic in catalog['topics'] if topic['business_id'] == business]
    with directory.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        for store in stores:
            with store.connection() as topic_db:
                if topic_db.execute("SELECT 1 FROM actions WHERE state IN ('queued','executing','submitted','unknown')").fetchone():
                    raise ValueError('请先处理当前账号的未完成动作')
        old = db.execute('SELECT account FROM businesses WHERE id=?', (business,)).fetchone()
        if expected is not None and (not old or old[0] != expected):
            raise ValueError('业务关联账号已变化，请重新确认')
        from .phone_control import held
        if old and (held(db, old[0], '') or held(db, account, '')):
            raise ValueError('手机正在人工接管，请先结束接管再关联账号')
        if old and db.execute('SELECT 1 FROM account_leases WHERE account_id=? AND expires>?', (old[0], time.time())).fetchone():
            raise ValueError('当前网页仍在执行任务，请完成后再关联账号')
        if not db.execute('UPDATE businesses SET account=? WHERE id=?', (account, business)).rowcount:
            raise ValueError('业务不存在')


def observe_account(store, body, db=None):
    if not store.workspace:
        return
    if db is None:
        with store.connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            return observe_account(store, body, connection)
    from .business_run import active
    if not active(store, db):
        return
    account = db.execute('SELECT account FROM directory.businesses WHERE id=?', (store.scope['business_id'],)).fetchone()[0]
    if body['state'] == 'logged_in' and body.get('account_id'):
        from .operator_targets import invalidate_account
        invalidate_account(store,db,body['platform'],body['account_id'])
    record = json.dumps({**body, 'checked': time.time()})
    previous = db.execute("""SELECT evidence, json_extract(record,'$.state'), json_extract(record,'$.account_id')
                           FROM directory.account_logins WHERE account_id=? AND platform=?""",
                          (account, body["platform"])).fetchone()
    if body["platform"].startswith("manual-") and (
        not previous or previous[1:] != (body["state"], body.get("account_id"))
    ):
        from .search_lesson_access import end_site_requests
        end_site_requests(db, account, body["platform"])
    evidence = record if body['state'] in {'logged_in', 'logged_out'} else previous[0] if previous else None
    db.execute('INSERT OR REPLACE INTO directory.account_logins VALUES (?,?,?,?)', (account, body['platform'], record, evidence))
    if body["state"] == "logged_in" and body.get("account_id"):
        from .execution.phone_scope import refresh
        refresh(db)
    if body['platform'] != 'xiaohongshu' or body['state'] != 'logged_in' or not body.get('account_id'):
        return
    # The browser partition persists across businesses. Previously approved actions retain their
    # own account snapshot and must still match the live page at submission.
    db.execute("UPDATE directory.accounts SET identity=?,conflict='' WHERE id=?", (body['account_id'], account))

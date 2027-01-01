"""Business-owned resources mirrored into topic ledgers for existing submit checks."""
import json
import uuid
from .asset_consent import withdraw_schedules
from .policy import now_iso


def synchronize(store, db):
    if not store.workspace or store.scope['archived'] or store.scope['business_archived']:
        return False
    with db:
        imports, mirrors, current, policy = changes(db, store.scope)
        if not imports and not mirrors and policy == json.loads(current['data']):
            return False
        db.execute('BEGIN IMMEDIATE')
        # Re-read under the write reservation; another writer may have synchronized already.
        imports, mirrors, current, policy = changes(db, store.scope)
        business = store.scope['business_id']
        for row in imports:
            db.execute("INSERT OR IGNORE INTO directory.resources VALUES (?,'asset',?,?,?)", (business, row['id'], row['data'], row['created']))
        for row in mirrors:
            from .folder_files import image_record_key
            image_record_key(db, 'asset', row['id'], {})
            db.execute("INSERT INTO objects VALUES (?,'asset',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (row['id'], row['data'], row['created']))
        withdraw_schedules(db, [row['id'] for row in mirrors if row.get('withdrawn')])
        changed = policy != json.loads(current['data'])
        if changed:
            version = current['version'] + 1
            db.execute('UPDATE settings SET version=?,data=? WHERE id=1', (version, json.dumps(policy, ensure_ascii=False)))
            db.execute("INSERT INTO objects VALUES (?,'policy',?,?)", (f'policy:{version}', json.dumps({'version': version, 'policy': policy}, ensure_ascii=False), now_iso()))
            db.execute("UPDATE actions SET state='cancelled' WHERE state='queued'")
            db.execute("UPDATE commands SET state='cancelled' WHERE state='queued'")
            from .workspace_execution import sync_actions
            sync_actions(store, db)
    return changed


def changes(db, scope):
    business = scope['business_id']
    local = {row['id']: dict(row) for row in db.execute("SELECT id,data,created FROM objects WHERE kind='asset'")}
    shared = {row['id']: dict(row) for row in db.execute("SELECT id,data,created FROM directory.resources WHERE business_id=? AND kind='asset'", (business,))}
    imports = [row for key, row in local.items() if key not in shared]
    mirrors = []
    for identity, row in shared.items():
        target = {**json.loads(row['data']), 'business_id': business, 'topic_id': scope['id']}
        if identity not in local or json.loads(local[identity]['data']) != target:
            previous = json.loads(local[identity]['data']) if identity in local else {}
            withdrawn = target.get('revoked') or target.get('consent_revision') != previous.get('consent_revision')
            mirrors.append({**row, 'data': json.dumps(target, ensure_ascii=False), 'withdrawn': withdrawn})
    current = db.execute('SELECT version,data FROM settings WHERE id=1').fetchone()
    policy = json.loads(current['data'])
    category = db.execute('SELECT category FROM directory.businesses WHERE id=?', (business,)).fetchone()[0]
    if policy['business_theme'] != category:
        policy.update(business_theme=category, business_subtype='')
    for key in ('knowledge', 'brand'):
        row = db.execute('SELECT data FROM directory.resources WHERE business_id=? AND kind=? AND id=?', (business, key, key)).fetchone()
        if row:
            policy[key] = json.loads(row[0])
    return imports, mirrors, current, policy


def save_policy(store, db, policy):
    if store.workspace:
        db.execute('UPDATE directory.businesses SET category=? WHERE id=?', (policy['business_theme'], store.scope['business_id']))
        for key in ('knowledge', 'brand'):
            db.execute('INSERT OR REPLACE INTO directory.resources VALUES (?,?,?,?,?)', (store.scope['business_id'], key, key, json.dumps(policy[key], ensure_ascii=False), now_iso()))


def withdraw_asset(store, identity):
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        updated = db.execute("""UPDATE objects SET data=json_set(data,'$.revoked',json('true'),
                              '$.consent_revision',?,'$.consent_withdrawn_at',?)
                              WHERE kind='asset' AND id=?""", (uuid.uuid4().hex, now_iso(), identity))
        if not updated.rowcount:
            raise ValueError("素材不存在")
        withdraw_schedules(db, [identity])
        if store.workspace:
            _save_asset_row(store, db, identity)


def _preserve_revision(store, db, identity, *, upload=False):
    if store.workspace:
        shared = db.execute("SELECT data FROM directory.resources WHERE business_id=? AND kind='asset' AND id=?",
                            (store.scope["business_id"], identity)).fetchone()
    else:
        shared = None
    local = db.execute("SELECT data FROM objects WHERE id=? AND kind='asset'", (identity,)).fetchone()
    if not local:
        return
    data = json.loads((shared or local)[0])
    revision = data.get("consent_revision")
    if upload and data.get("revoked") and not revision:
        revision = uuid.uuid4().hex
    if revision and revision != json.loads(local[0]).get("consent_revision"):
        db.execute("UPDATE objects SET data=json_set(data,'$.consent_revision',?,'$.consent_withdrawn_at',?) "
                   "WHERE kind='asset' AND id=?", (revision, data.get("consent_withdrawn_at"), identity))
        withdraw_schedules(db, [identity])


def save_generated_cover(store, identity, metadata):
    # Generation can reuse an active image, but only a new upload can renew consent.
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if store.workspace:
            shared = db.execute("SELECT data FROM directory.resources WHERE business_id=? AND kind='asset' AND id=?",
                                (store.scope['business_id'], identity)).fetchone()
            if shared:
                asset = json.loads(shared[0])
                if asset.get('revoked') or not asset.get('authorized'):
                    return False
        updated = db.execute("UPDATE objects SET data=json_patch(data, ?) WHERE id=? AND kind='asset' "
                             "AND json_extract(data,'$.authorized')=1 AND COALESCE(json_extract(data,'$.revoked'),0)=0",
                             (json.dumps(metadata), identity))
        if not updated.rowcount:
            return False
        if store.workspace:
            _preserve_revision(store, db, identity)
            _save_asset_row(store, db, identity)
        return True


def save_uploaded_asset(store, identity):
    # A validated upload carries fresh consent even when its content hash already exists.
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        _preserve_revision(store, db, identity, upload=True)
        db.execute("UPDATE objects SET data=json_set(json_remove(data,'$.recycle_id'),'$.authorized',json('true'),'$.revoked',json('false')) WHERE id=? AND kind='asset'", (identity,))
        if store.workspace:
            _save_asset_row(store, db, identity)


def authorize_restored_image(store, db, identity):
    # A migrated image starts a new consent period. Old reviews cannot revive.
    updated = db.execute("""UPDATE objects SET data=json_set(data,'$.authorized',json('true'),'$.consent_revision',?)
                            WHERE kind='asset' AND id=? AND json_type(data,'$.authorized')='false'
                            AND COALESCE(json_extract(data,'$.revoked'),0)=0""", (uuid.uuid4().hex, identity))
    if not updated.rowcount:
        raise ValueError("图片授权已变化，请刷新后重试")
    _save_asset_row(store, db, identity)


def _save_asset_row(store, db, identity):
    row = db.execute("SELECT * FROM objects WHERE id=? AND kind='asset'", (identity,)).fetchone()
    db.execute("INSERT OR REPLACE INTO directory.resources VALUES (?,'asset',?,?,?)", (store.scope['business_id'], identity, row['data'], row['created']))
    from .folder_files import queue
    data = json.loads(row['data'])
    if data.get('revoked') or not data.get('authorized'):
        db.execute("DELETE FROM directory.business_files WHERE business_id=? AND topic='' AND kind='asset' AND record=? AND state='pending'",
                   (store.scope['business_id'],identity))
    else:
        queue(store, db, 'asset', identity, data)

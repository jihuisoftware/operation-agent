"""Immutable final manuscript, ordered assets, sources and policy at reservation time."""
import base64
import hashlib
import json
import uuid
from .policy import now_iso
from .store import encoded


def capture(db, action, version, policy):
    if action['kind'] != 'publish':
        return action
    from .creative_preview import require_title
    require_title(action["content"])
    assets, sources = [], []
    for kind, ids, target in [('asset', action['content'].get('asset_ids', []), assets),
                              ('source', action['content'].get('source_ids', []), sources)]:
        for identity in ids:
            row = db.execute('SELECT data FROM objects WHERE id=? AND kind=?', (identity, kind)).fetchone()
            data = json.loads(row[0]) if row else {'missing': True}
            keys = ('name', 'file', 'sha256', 'authorized', 'revoked', 'consent_revision') if kind == 'asset' else ('title', 'url', 'author', 'published_at', 'collected_at')
            target.append({'id': identity, **{k: data[k] for k in keys if k in data}, 'missing': not bool(row)})
    identity = 'publication-snapshot:' + uuid.uuid4().hex
    data = {'id': identity, 'created': now_iso(), 'account_id': action['account_id'], 'policy_version': version,
            'policy': policy, 'content': action['content'], 'assets': assets, 'sources': sources,
            'content_hash': hashlib.sha256(encoded(action['content']).encode()).hexdigest()}
    if action.get('debug_authorization'):
        grant = db.execute("SELECT data FROM objects WHERE id=? AND kind='debug_action_grant'", (action['debug_authorization'],)).fetchone()
        data['debug_authorization'] = json.loads(grant[0])
    db.execute("INSERT INTO objects VALUES (?, 'publication_snapshot', ?, ?)", (identity, encoded(data), data['created']))
    return {**action, 'snapshot_id': identity}


def read(store, action_id):
    with store.connection() as db:
        row = db.execute('SELECT data FROM actions WHERE id=?', (action_id,)).fetchone()
        if not row:
            raise ValueError('动作不存在')
        action = json.loads(row[0])
        identity = action.get('snapshot_id')
        saved = db.execute("SELECT data FROM objects WHERE id=? AND kind='publication_snapshot'", (identity,)).fetchone()
    if saved:
        return json.loads(saved[0])
    raise ValueError('发布快照不存在')


def asset_bytes(row, store=None):
    from .folder_files import verified_bytes
    return verified_bytes(store, 'asset', row['id'], row.get('file', ''))


def image(store, action_id, asset_id):
    snapshot = read(store, action_id)
    asset = next((a for a in snapshot['assets'] if a['id'] == asset_id), None)
    if not asset:
        raise ValueError('图片不属于此最终稿')
    return {'name': asset['name'], 'data': base64.b64encode(asset_bytes(asset, store)).decode()}

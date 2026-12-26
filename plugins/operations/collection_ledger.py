"""Durable read-attempt budget and retry state, scoped to one Profile database."""
import hashlib
import json
import time

from .policy import stored_policy, now_iso
from .store import encoded

_ANY_SOURCE = object()


def save(store, kind, identity, data):
    with store.connection() as db:
        write(store, db, kind, identity, data)


def source_key(db, identity):
    # Re-reading a URL must never replace the version in the bin, or let an
    # old citation silently resolve to the newly collected document.
    if db.execute("SELECT 1 FROM objects WHERE id=? AND kind IN ('recycled_source','removed_material')",(identity,)).fetchone():
        import uuid
        return uuid.uuid4().hex
    return identity


def write(store, db, kind, identity, data):
    from .run_scope import annotate
    if kind=='source':
        from .recycle_materials import blocked
        if blocked(db,data.get('url') or ''):
            raise ValueError('该链接已设置为不再采集')
        if db.execute("SELECT 1 FROM objects WHERE id=? AND kind IN ('recycled_source','removed_material')",(identity,)).fetchone():
            raise ValueError('来源仍在回收站，请先恢复或彻底删除')
    data = annotate(store, data)
    db.execute('INSERT INTO objects VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
               (identity, kind, encoded(data), now_iso()))


def load(store, identity):
    with store.connection() as db:
        row = db.execute('SELECT data FROM objects WHERE id=?', (identity,)).fetchone()
    return json.loads(row[0]) if row else None


def check(store, policy):
    from .plan_controls import check_cancelled
    check_cancelled(store)
    store.renew()
    if store.policy()[1] != policy or policy['paused'] or not policy['enabled']:
        raise ValueError('运营规则变更或已暂停，停止采集')


def budget(store, day):
    saved = load(store, 'collection-budget:' + day)
    return saved['used'] if saved else 0


def check_persisted(db, policy):
    # Legacy settings can omit new defaults without representing a rule change.
    current = stored_policy(json.loads(db.execute('SELECT data FROM settings WHERE id=1').fetchone()[0]))
    if current != policy:
        raise ValueError('运营规则变更，停止采集')


def reserve(store, policy, day, url, *, recheck=False, claim=None, expected_source=_ANY_SOURCE, max_attempts=3,
            scout=None):
    """Charge before network I/O; a crash does not refund an attempted request."""
    check(store, policy)
    identity = 'collection-attempt:' + hashlib.sha256(f'{day}:{url}'.encode()).hexdigest()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        check_persisted(db, policy)
        from .recycle_materials import blocked
        if blocked(db,url) or (scout and not scout.available(db, url)):
            return None
        row = db.execute('SELECT data FROM objects WHERE id=?', (identity,)).fetchone()
        attempts = json.loads(row[0])['attempts'] if row else 0
        if attempts >= max_attempts:
            return None
        key = 'collection-budget:' + day
        saved = db.execute('SELECT data FROM objects WHERE id=?', (key,)).fetchone()
        totals = json.loads(saved[0]) if saved else {}
        used = totals.get('used', 0)
        if used >= policy['limits']['source']:
            return None
        if not admit_read(db, policy['topic'], url, claim, expected_source):
            return None
        from .workspace_execution import charge
        charge(store, db, day, 'source')
        for object_key, kind, data in ((key, 'collection_budget', {'day': day, 'used': used + 1, 'rechecks': totals.get('rechecks', 0) + int(recheck)}),
                                (identity, 'collection_attempt', {'day': day, 'url': url, 'attempts': attempts + 1})):
            db.execute('INSERT INTO objects VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
                       (object_key, kind, encoded(data), now_iso()))
    return attempts + 1


def admit_read(db, topic, url, claim, expected_source):
    now = time.time()
    live = db.execute('SELECT 1 FROM collection_read_claims WHERE topic=ops_topic_key(?) AND url=? AND expires>?', (topic, url, now)).fetchone()
    if live:
        return False
    if claim:
        row = db.execute('SELECT source_id FROM collection_urls WHERE topic=ops_topic_key(?) AND url=?', (topic, url)).fetchone()
        if expected_source is not _ANY_SOURCE and (row[0] if row else None) != expected_source:
            return False
        db.execute('INSERT OR REPLACE INTO collection_read_claims VALUES (ops_topic_key(?),?,?,?)', (topic, url, claim, now + 600))
    return True


def release_read(db, topic, url, token):
    return db.execute('DELETE FROM collection_read_claims WHERE topic=ops_topic_key(?) AND url=? AND token=?',
                      (topic, url, token)).rowcount


def read_heartbeat(store, policy, url, token):
    if not token:
        return None
    renewed = time.monotonic()

    def renew():
        nonlocal renewed
        if time.monotonic() - renewed < 60:
            return
        check(store, policy)
        with store.connection() as db:
            updated = db.execute('UPDATE collection_read_claims SET expires=? WHERE topic=ops_topic_key(?) AND url=? AND token=?',
                                 (time.time() + 600, policy['topic'], url, token))
            if not updated.rowcount:
                raise ValueError('采集读取租约已变化，停止下载图片')
        renewed = time.monotonic()
    return renew

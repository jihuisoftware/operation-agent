"""Inspect existing SQLite structures without turning every status read into a writer."""
import json
import re


def names(db, namespace='main'):
    if namespace not in {'main', 'directory'}:
        raise ValueError('未知运营数据库')
    return {row[0] for row in db.execute(f'SELECT name FROM {namespace}.sqlite_master')}


def ready(db, schema, namespace='main'):
    expected = set(re.findall(r'CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|TRIGGER)\s+IF\s+NOT\s+EXISTS\s+(?:\w+\.)?(\w+)', schema, re.IGNORECASE))
    return expected <= names(db, namespace)


def upgrade_business_files(db):
    def columns():
        return {row[1] for row in db.execute("PRAGMA table_info(business_files)")}

    additions = {"payload": "BLOB", "original": "TEXT"}
    if additions.keys() <= columns():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    present = columns()
    for name, datatype in additions.items():
        if name not in present:
            db.execute(f"ALTER TABLE business_files ADD COLUMN {name} {datatype}")


def _missing_url_metadata(db):
    present = {row[1] for row in db.execute('PRAGMA table_info(collection_urls)')}
    return [name for name in ('title', 'author', 'published_at') if name not in present]


def _upgrade_url_metadata(db):
    if not _missing_url_metadata(db):
        return
    # A second process may have completed the upgrade while we waited for the lock.
    db.execute('BEGIN IMMEDIATE')
    missing = _missing_url_metadata(db)
    if not missing:
        return
    for name in missing:
        db.execute(f'ALTER TABLE collection_urls ADD COLUMN {name} TEXT')
    columns = ', '.join(missing)
    fields = ', '.join(f"json_extract(data, '$.{name}')" for name in missing)
    db.execute(f"UPDATE collection_urls SET ({columns})=(SELECT {fields} FROM objects "
               "WHERE kind='source' AND id=collection_urls.source_id)")


def initialize_topic(store):
    from .store import SCHEMA, DEFAULT, encoded
    from .execution.layout_holds import scope_legacy_comments
    from . import platform_evidence, trial_attribution, trial_rollback
    from .learning import metric_recovery
    from .login_history import SCHEMA as LOGIN_HISTORY
    from .collection_failures import remove_failed_sources
    from .business_store import SCHEMA as BUSINESS_SCHEMA
    from .workspace_storage import ready as ownership_ready, initialize as initialize_ownership
    with store.connection() as db:
        schema = SCHEMA + BUSINESS_SCHEMA + trial_attribution.SCHEMA + trial_rollback.SCHEMA + ("" if store.workspace else LOGIN_HISTORY)
        if store.workspace:
            schema += metric_recovery.SCHEMA + platform_evidence.SCHEMA
        complete = ready(db, schema)
        owned = not store.scope or ownership_ready(db, store.scope)
        if not complete:
            db.executescript(schema)
        _upgrade_url_metadata(db)
        row = db.execute('SELECT data FROM settings WHERE id=1').fetchone()
        if not row:
            db.execute('INSERT OR IGNORE INTO settings VALUES (1,0,?)', (encoded(DEFAULT),))
            row = db.execute('SELECT data FROM settings WHERE id=1').fetchone()
        if json.loads(row[0]).get('schema_version') != 5:
            raise ValueError('不支持旧运营规则，请清理开发数据后重新开始')
        if not owned:
            initialize_ownership(db, store.scope)
        scope_legacy_comments(db)
        remove_failed_sources(db)
        trial_attribution.adopt_legacy(store, db)
        if store.workspace:
            metric_recovery.reconcile(store, db)

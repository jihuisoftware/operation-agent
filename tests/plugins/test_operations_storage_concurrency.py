"""Read-heavy recovery and account guards cooperate with active SQLite transactions."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import threading

import pytest

from plugins.operations import execution_pause, execution_resume
from plugins.operations.workspaces import Workspaces


def test_interrupted_workspace_creation_can_be_retried_without_an_obsolete_database(tmp_path, monkeypatch):
    from plugins.operations import workspaces

    with monkeypatch.context() as patch:
        patch.setattr(workspaces, 'SCHEMA', workspaces.SCHEMA + '\nSELECT * FROM missing_bootstrap_input;')
        with pytest.raises(sqlite3.OperationalError, match='missing_bootstrap_input'):
            Workspaces(tmp_path)

    directory = Workspaces(tmp_path)
    assert len(directory.catalog()['accounts']) == 1
    assert Workspaces(tmp_path).resolve()['id'] == directory.resolve()['id']


def test_existing_unversioned_topics_still_require_explicit_recovery(tmp_path):
    from contextlib import closing

    with closing(sqlite3.connect(tmp_path / 'workspaces.db')) as db:
        db.execute('CREATE TABLE topics(id TEXT PRIMARY KEY)')
    with pytest.raises(ValueError, match='开发数据格式已变化'):
        Workspaces(tmp_path)


def test_readiness_checks_account_conflicts_while_directory_has_a_writer(tmp_path):
    from plugins.operations.readiness import conditions

    directory = Workspaces(tmp_path)
    store = directory.store()
    _, policy = store.policy()
    with directory.connection() as db:
        db.execute("UPDATE accounts SET conflict='other'")
    with ThreadPoolExecutor(max_workers=1) as pool, directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        pending = pool.submit(conditions, store, policy)
        try:
            rows = pending.result(timeout=3)
        finally:
            db.rollback()
    assert any('账号与已有账号重复' in reason for reason in rows['publish']['reasons'])


def test_worker_heartbeat_visible_before_board_receipt_lookup(tmp_path, monkeypatch):
    from plugins.operations import kanban_receipts, workspace_broker

    directory = Workspaces(tmp_path)
    store = directory.store()
    changed = kanban_receipts.changed
    seen = []

    def check_receipts(db):
        with store.connection() as reader:
            seen.extend(row[0] for row in reader.execute("SELECT id FROM workers"))
        return changed(db)

    monkeypatch.setattr(kanban_receipts, 'changed', check_receipts)
    workspace_broker.poll(directory, store.scope['account'], 'window', True)
    assert seen == ['window']


def test_workspace_lookup_keeps_gateway_loop_responsive_and_binds_profile(tmp_path, monkeypatch):
    from starlette.requests import Request
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    from plugins.operations.dashboard.workspace_api import request_scope
    from plugins.operations.workspaces import ACTIVE_SCOPE

    async def probe():
        loop = asyncio.get_running_loop()
        original = Workspaces.connection

        def connection(directory):
            # A blocked database open must leave the same loop free to answer a ticket.
            answered = threading.Event()
            loop.call_soon_threadsafe(answered.set)
            assert answered.wait(3)
            return original(directory)

        monkeypatch.setattr(Workspaces, 'connection', connection)
        request = Request({'type': 'http', 'path': '/api/plugins/operations/platforms',
                           'method': 'GET', 'headers': [], 'query_string': b''})
        async with request_scope(request):
            assert ACTIVE_SCOPE.get() == (scope['business_id'], scope['id'])
        assert ACTIVE_SCOPE.get() is None

    token = set_hermes_home_override(tmp_path)
    try:
        scope = Workspaces().resolve()
        asyncio.run(probe())
    finally:
        reset_hermes_home_override(token)


@pytest.mark.parametrize('entry', ['store', 'directory'])
def test_opening_initialized_storage_does_not_wait_for_unrelated_writer(tmp_path, monkeypatch, entry):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    directory = Workspaces()
    store = directory.store()
    def read():
        fresh = Workspaces(directory.root)
        return fresh.store().policy() if entry == 'store' else fresh.catalog()
    with ThreadPoolExecutor(max_workers=1) as pool, store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("INSERT INTO events(at,kind,data) VALUES ('now','writer','{}')")
        pending = pool.submit(read)
        try:
            result = pending.result(timeout=3)
            assert result
        finally:
            db.rollback()


def test_failed_topic_startup_cannot_roll_back_a_preceding_business_stop(tmp_path, monkeypatch):
    from plugins.operations import workspace_resources

    directory = Workspaces(tmp_path)
    store = directory.store()
    store.put("content_release", {"state": "scheduled", "revision": 1}, "content-release:original")
    directory.create("新业务")

    def interrupted(*args):
        raise sqlite3.OperationalError("interrupted mirror")

    with monkeypatch.context() as patch:
        patch.setattr(workspace_resources, "synchronize", interrupted)
        with pytest.raises(sqlite3.OperationalError, match="interrupted mirror"):
            directory.store(store.scope["business_id"], store.scope["id"])
    # Inspect before reopening a Store could itself complete the cleanup.
    with closing(sqlite3.connect(store.path, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        status = db.execute("SELECT json_extract(data,'$.state') FROM objects WHERE id='content-release:original'")
        assert status.fetchone() == ("cancelled",)


def test_unchanged_shared_asset_mirror_does_not_acquire_write_lock(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    directory = Workspaces()
    original = directory.store()
    original.put('asset', {'authorized': True, 'name': '已授权素材'}, 'asset')
    from plugins.operations.workspace_resources import save_uploaded_asset
    save_uploaded_asset(original, 'asset')
    peer = directory.create('同业务主题', business=original.scope['business_id'])
    assert directory.store(peer['business_id'], peer['topic_id']).objects('asset')[0]['topic_id'] == peer['topic_id']
    with ThreadPoolExecutor(max_workers=1) as pool, original.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        future = pool.submit(lambda: Workspaces(directory.root).store(peer['business_id'], peer['topic_id']).objects('asset'))
        try:
            rows = future.result(timeout=3)
            assert rows[0]['topic_id'] == peer['topic_id']
        finally:
            db.rollback()
    with directory.connection() as db:
        db.execute("UPDATE resources SET data=json_set(data,'$.revoked',1) WHERE id='asset'")
    assert directory.store(peer['business_id'], peer['topic_id']).objects('asset')[0]['revoked'] == 1


def test_attach_failure_closes_the_partially_opened_connection(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    connect = sqlite3.connect
    closed = []
    class LockedAttachment(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith('ATTACH DATABASE'):
                raise sqlite3.OperationalError('database is locked')
            return super().execute(sql, *args)
        def close(self):
            closed.append(True)
            return super().close()
    monkeypatch.setattr(sqlite3, 'connect', lambda *args, **kwargs: connect(*args, **kwargs, factory=LockedAttachment))
    with pytest.raises(sqlite3.OperationalError, match='locked'), store.connection():
        pytest.fail('不能进入未成功附加共享库的事务')
    assert closed == [True]


def test_http_lock_contention_is_retryable_without_replaying_the_request(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from hermes_cli import web_server
    from plugins.operations.store import Store
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('development:\n  operations_debug: true\n')
    store = Workspaces().store()
    calls = []
    def blocked(self, *args, **kwargs):
        calls.append(True)
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(Store, '__init__', blocked)
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get('/api/plugins/operations/debug', params={'business_id': store.scope['business_id'], 'topic_id': store.scope['id']})
    assert response.status_code == 503 and response.headers['retry-after'] == '1'
    assert '不要重复提交' in response.json()['detail']
    assert calls == [True]


def test_empty_recovery_can_read_while_another_writer_is_active(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    with ThreadPoolExecutor(max_workers=1) as pool, store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("INSERT INTO events(at,kind,data) VALUES ('now','writer','{}')")
        pending = pool.submit(execution_resume.recover, store)
        try:
            pending.result(timeout=3)
        finally:
            db.rollback()
    assert not store.objects('execution_resume')


def test_block_uses_account_binding_from_its_own_transaction(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("INSERT INTO directory.accounts(id) VALUES ('changed-in-transaction')")
        db.execute("UPDATE directory.businesses SET account='changed-in-transaction' WHERE id=?", (store.scope['business_id'],))
        execution_pause.set_block(store, db, {'error_code': 'AUTH_REQUIRED', 'error': '等待重新登录'})
        assert db.execute("SELECT 1 FROM directory.preferences WHERE id='execution-block:changed-in-transaction'").fetchone()
        execution_pause.clear_block(store, db)
        assert not db.execute("SELECT 1 FROM directory.preferences WHERE id='execution-block:changed-in-transaction'").fetchone()


def test_waiting_command_poll_is_read_only_until_a_command_expires(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    command = store.enqueue('account', {})
    with ThreadPoolExecutor(max_workers=1) as pool, store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("INSERT INTO events(at,kind,data) VALUES ('now','writer','{}')")
        pending = pool.submit(store.command, command)
        try:
            result = pending.result(timeout=3)
        finally:
            db.rollback()
    assert result['state'] == 'queued'

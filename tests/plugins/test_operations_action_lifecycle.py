"""Operator evidence, independent review deadlines, snapshots and retention contracts."""
from copy import deepcopy
from datetime import datetime, timedelta, UTC
from io import BytesIO
import json
import time
from PIL import Image
import pytest
from plugins.operations.store import Store, encoded
from plugins.operations.policy import DEFAULT
from plugins.operations import service
from plugins.operations.recovery import reconcile_pending
from plugins.operations.review_queue import request_check, load


def setup_store(tmp_path):
    store = Store(tmp_path / 'operations.db')
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic='测试', goal='闭环核对', account_id='me')
    policy['modules']['publish'] = True
    policy['limits']['publish'] = 10
    store.configure(policy, 0)
    return store, policy


def submit(store, target='draft'):
    action = {'kind': 'publish', 'account_id': 'me', 'target': target,
              'content': {'title': '固定标题', 'body': '固定正文', 'asset_ids': [], 'source_ids': []}}
    identity = store.reserve_action(action, 1)
    command = store.claim('desktop')
    result = {'state': 'submitted', 'url': 'https://www.xiaohongshu.com/explore/new', 'evidence': '平台接收回执',
              'publication': {'execution': 'submitted', 'platform': 'unknown', 'content': 'unknown'}}
    store.acknowledge(command['id'], 'desktop', result)
    return identity, command, result


def test_manual_conclusion_preserves_evidence_and_wins_over_inflight_review(tmp_path):
    from plugins.operations.publication_status import complete
    from plugins.operations.action_details import detail
    store, _ = setup_store(tmp_path)
    identity, _, receipt = submit(store)
    verify = store.claim('desktop')
    service.resolve_action(store, identity, 'published', '人工看到作者、图文和已发布状态')
    store.acknowledge(verify['id'], 'desktop', {'state': 'unknown', 'error': '迟到的网页失败'})
    row = store.snapshot()['actions'][0]
    result = json.loads(row['result'])
    assert row['state'] == 'published' and complete(row)
    assert result['url'] == receipt['url'] and result['publication'] == receipt['publication']
    assert result['manual_verification']['evidence'] == '人工看到作者、图文和已发布状态'
    history = detail(store, identity)['manual_history']
    assert len(history) == 1 and history[0]['previous_result'] == receipt
    assert detail(store, identity)['tracking']['state'] == 'manual'


def test_receipt_is_atomic_with_independent_queue_and_duplicate_checks_are_idempotent(tmp_path):
    store, _ = setup_store(tmp_path)
    identity, command, receipt = submit(store)
    store.acknowledge(command['id'], 'desktop', receipt)
    first = request_check(Store(store.path), identity)['command_id']
    assert request_check(Store(store.path), identity)['command_id'] == first
    with store.connection() as db:
        db.execute('UPDATE commands SET expires=? WHERE id=?', (time.time() - 1, command['id']))
        queued = db.execute('SELECT * FROM commands WHERE id=?', (first,)).fetchone()
        assert queued['expires'] > time.time() and queued['kind'] == 'verify'
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1
    assert Store(store.path).snapshot()['actions'][0]['state'] == 'submitted'
    assert store.claim('desktop')['id'] == first


def test_reviewing_continues_beyond_three_checks_and_rejection_stops_with_notice(tmp_path, monkeypatch):
    monkeypatch.setattr('plugins.operations.workflow.browser', lambda *_: {'state': 'logged_in', 'account_id': 'me'})
    store, policy = setup_store(tmp_path)
    identity, _, _ = submit(store)
    now = datetime.now(UTC)
    for attempt in range(5):
        command = store.claim('desktop')
        assert command and command['kind'] == 'verify'
        store.acknowledge(command['id'], 'desktop', {'state': 'submitted', 'evidence': '审核中',
            'publication': {'execution': 'verified', 'platform': 'reviewing', 'content': 'matched'}})
        with store.connection() as db:
            tracking = load(db, identity)
        assert tracking['state'] == 'active' and tracking['attempts'] == attempt + 1
        reconcile_pending(store, policy, '2026-11-01', now + timedelta(hours=attempt + 2))
    command = store.claim('desktop')
    store.acknowledge(command['id'], 'desktop', {'state': 'submitted', 'evidence': '审核未通过', 'note_id': 'new',
        'publication': {'execution': 'verified', 'platform': 'rejected', 'content': 'matched'}})
    reconcile_pending(store, policy, '2026-11-01', now + timedelta(days=1))
    assert store.claim('desktop') is None
    with store.connection() as db:
        from plugins.operations.publication_attempts import retryable
        row = dict(db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone())
        assert row['state'] == 'failed' and retryable(db, row)
        assert load(db, identity)['state'] == 'done'
        notices = db.execute("SELECT data FROM events WHERE kind='publication_notice'").fetchall()
        assert len(notices) == 1 and json.loads(notices[0][0])['platform'] == 'rejected'
    assert service.retry_action(store, identity)
    with pytest.raises(ValueError):
        service.retry_action(store, identity)


def test_expired_undispatched_action_is_retryable_and_drops_its_latch(tmp_path, monkeypatch):
    monkeypatch.setattr('plugins.operations.workflow.browser', lambda *_: {'state': 'logged_in', 'account_id': 'me'})
    """A command no desktop ever received must not read as a pending verification."""
    from plugins.operations.action_details import detail
    from plugins.operations.execution_pause import block
    store, _ = setup_store(tmp_path)
    identity = store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft',
                                     'content': {'title': '固定标题', 'body': '固定正文', 'asset_ids': [], 'source_ids': []}}, 1)
    with store.connection() as db:
        db.execute('UPDATE commands SET expires=? WHERE action_id=?', (time.time() - 1, identity))
    assert store.claim('desktop') is None
    assert store.snapshot()['actions'][0]['state'] == 'blocked'
    assert block(store)['error_code'] == 'COMMAND_EXPIRED'
    view = detail(store, identity)
    assert view['can_retry'] is True
    assert view['issue']['kind'] == 'not_executed' and '可直接重新发布' in view['issue']['title']
    service.retry_action(store, identity)
    assert block(store) is None
    claimed = store.claim('desktop')
    assert claimed
    assert claimed['kind'] == 'publish' and claimed['payload']['content']['title'] == '固定标题'


def test_blocked_retry_after_a_precheck_stopped_attempt_stays_repeatable(tmp_path, monkeypatch):
    monkeypatch.setattr('plugins.operations.workflow.browser', lambda *_: {'state': 'logged_in', 'account_id': 'me'})
    """The reported shape: the upload guard stopped before the click, then a retry the desktop
    never received. The earlier attempt must not fence the block forever."""
    from plugins.operations.action_details import detail
    from plugins.operations.execution_pause import block
    from plugins.operations.publication_precheck import conclude
    store, _ = setup_store(tmp_path)
    content = {'title': '固定标题', 'body': '固定正文', 'asset_ids': [], 'source_ids': []}
    identity = store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft', 'content': content}, 1)
    stopped = store.claim('desktop')
    assert stopped
    error = '图片尚未完成上传或处理'
    for phase in ('started', 'failed'):
        store.put('browser_step', {'command_id': stopped['id'], 'name': 'submit', 'phase': phase, 'sequence': 7,
                                   'error': None if phase == 'started' else error}, f'browser-step:{stopped["id"]}:{phase}')
    store.acknowledge(stopped['id'], 'desktop', {'state': 'unknown', 'submitted': True, 'dispatch_state': 'submission_started',
                                                 'error': error, 'error_code': 'BROWSER_UNAVAILABLE'})
    with store.connection() as db:
        from plugins.operations.publication_precheck import precheck_failed
        row = dict(db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone())
        last = dict(db.execute('SELECT rowid,* FROM commands WHERE action_id=? ORDER BY rowid DESC LIMIT 1', (identity,)).fetchone())
        assert precheck_failed(db, last)
        assert row['state'] == 'failed' and json.loads(row['result'])['error_code'] == 'UPLOAD_NOT_READY'
    # The upload failure latches the account until a fresh preflight; the operator starts a new
    # batch, whose read-only account probe clears it (`execution_preflight.verify_for_start`).
    from plugins.operations.execution_pause import clear_block
    with store.connection() as db:
        clear_block(store, db)
    undispatched = service.retry_action(store, identity)
    with store.connection() as db:
        db.execute('UPDATE commands SET expires=? WHERE id=?', (time.time() - 1, undispatched))
    assert store.claim('desktop') is None
    assert store.snapshot()['actions'][0]['state'] == 'blocked'
    assert block(store)['error_code'] == 'COMMAND_EXPIRED'
    view = detail(store, identity)
    assert view['can_retry'] is True and view['issue']['kind'] == 'not_executed'
    service.retry_action(store, identity)
    assert block(store) is None


def test_expiry_latch_clears_only_for_undispatched_commands(tmp_path):
    from plugins.operations.execution_pause import block, clear_expiry, set_block
    store, _ = setup_store(tmp_path)
    with store.connection() as db:
        set_block(store, db, {'error_code': 'AUTH_REQUIRED', 'error': '账号已退出，请重新登录后手动继续'})
        assert clear_expiry(store, db) == '账号已退出，请重新登录后手动继续'
        assert block(store, db)['error_code'] == 'AUTH_REQUIRED'
        set_block(store, db, {'error_code': 'COMMAND_EXPIRED', 'submitted': False, 'error': '桌面未接收任务'})
        assert clear_expiry(store, db) is None
        assert block(store, db) is None


def test_final_snapshot_survives_source_and_policy_edits(tmp_path):
    from plugins.operations.publication_snapshot import read, image
    store, policy = setup_store(tmp_path)
    raw = BytesIO()
    Image.new('RGB', (4, 4), 'white').save(raw, format='PNG')
    asset = store.add_asset('original.png', raw.getvalue(), True)
    store.put('source', {'title': '最初来源', 'url': 'https://example.org/source'}, 'source')
    content = {'title': '固定标题', 'body': '固定正文', 'asset_ids': [asset], 'source_ids': ['source']}
    identity = store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft', 'content': content}, 1)
    store.put('source', {'title': '后来来源', 'url': 'https://example.org/new'}, 'source')
    policy['topic'] = '后来主题'
    store.configure(policy, 1)
    snapshot = read(Store(store.path), identity)
    assert snapshot['content'] == content and snapshot['sources'][0]['title'] == '最初来源'
    assert snapshot['policy_version'] == 1 and snapshot['policy']['topic'] == '测试'
    assert image(store, identity, asset)['name'] == 'original.png'
    with pytest.raises(ValueError, match='不属于'):
        image(store, identity, 'unrelated')


def test_visual_similarity_is_reference_only_even_for_same_pixels(tmp_path, monkeypatch):
    from plugins.operations.publication_images import verify_images
    from plugins.operations import publication_images
    from plugins.operations.image_comparison import compare
    store, _ = setup_store(tmp_path)
    original, other = BytesIO(), BytesIO()
    picture = Image.new('RGB', (16, 16), 'white')
    picture.save(original, format='PNG', compress_level=0)
    picture.save(other, format='PNG', compress_level=9)
    asset = store.add_asset('cover.png', original.getvalue(), True)
    store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft', 'content': {'title': '图', 'body': '文', 'asset_ids': [asset]}}, 1)
    command = store.claim('desktop')
    monkeypatch.setattr(publication_images, 'download', lambda *_args, **_kw: other.getvalue())
    result = verify_images(store, command['id'], 'desktop', ['https://sns.xhscdn.com/cover.png'])
    assert result['state'] == 'incomplete'
    reference = result['comparisons'][0]
    assert reference['pixels_equal'] and reference['similarity'] == 1 and reference['reference_only']
    dark = BytesIO()
    Image.new('RGB', (16, 16), 'black').save(dark, format='PNG')
    assert compare(original.getvalue(), dark.getvalue())['similarity'] == 0


def test_retention_preserves_unresolved_and_exports_local_diagnostic(tmp_path):
    import base64
    from zipfile import ZipFile
    from plugins.operations.browser_evidence import record_step, steps
    from plugins.operations.evidence_storage import cleanup, configure, diagnostic
    store, _ = setup_store(tmp_path)
    identity = store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft', 'content': {'title': '测试', 'body': '正文'}}, 1)
    command = store.claim('desktop')
    record_step(store, command['id'], 'desktop', {'sequence': 1, 'name': 'submit', 'phase': 'failed', 'error': '提交断线'})
    store.acknowledge(command['id'], 'desktop', {'state': 'unknown', 'error': '提交断线'})
    with store.connection() as db:
        db.execute("UPDATE events SET at='2025-01-01T00:00:00+00:00' WHERE kind='browser_step'")
    configure(store, {'days': 7, 'automatic': True})
    assert cleanup(store)['steps_deleted'] == 0
    package = diagnostic(store, identity)
    with ZipFile(BytesIO(base64.b64decode(package['data']))) as archive:
        exported = json.loads(archive.read('diagnostic.json'))
        assert exported['action']['id'] == identity and len(exported['steps']) == 1
    service.resolve_action(store, identity, 'confirmed_not_published', '人工确认无新增笔记')
    assert cleanup(store)['steps_deleted'] == 1
    assert steps(store, identity) == []
    assert store.objects('publication_snapshot') and store.objects('manual_conclusion')


def test_private_management_routes_are_authenticated_and_profile_local(tmp_path, monkeypatch):
    from pathlib import Path
    from starlette.testclient import TestClient
    from hermes_constants import set_hermes_home_override, reset_hermes_home_override
    from hermes_cli import web_server
    home = tmp_path / 'home'
    other = home / 'profiles' / 'other'
    other.mkdir(parents=True)
    for directory in (home, other):
        (directory / 'config.yaml').write_text('{}')
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setenv('HERMES_HOME', str(home))
    token = set_hermes_home_override(str(home))
    try:
        store = Store()
        policy = deepcopy(DEFAULT)
        policy.update(enabled=True, topic='测试', goal='核对', account_id='me')
        policy['modules']['publish'] = True
        store.configure(policy, 0)
        identity, _, _ = submit(store)
        with TestClient(web_server.app) as client:
            path = '/api/plugins/operations'
            for route in (f'/actions/{identity}/detail', f'/actions/{identity}/diagnostic', '/evidence-storage'):
                assert client.get(path + route).status_code in (401, 403)
            client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
            detail = client.get(f'{path}/actions/{identity}/detail')
            assert detail.status_code == 200, detail.text
            assert detail.json()['snapshot']['content']['title'] == '固定标题'
            command = client.post(f'{path}/actions/{identity}/check').json()['command_id']
            assert client.post(f'{path}/actions/{identity}/check').json()['command_id'] == command
            assert client.get(f'{path}/actions/{identity}/detail?profile=other').status_code == 400
            assert client.post(f'{path}/actions/{identity}/check?profile=other').status_code == 400
            assert client.get(f'{path}/actions/{identity}/diagnostic?profile=other').status_code == 400
            assert client.put(path + '/evidence-storage', json={'days': 7, 'automatic': True}).status_code == 200
            assert client.get(path + '/evidence-storage?profile=other').json()['settings'] == {'days': 30, 'automatic': False}
            assert client.get(f'{path}/actions/{identity}/diagnostic').status_code == 200
    finally:
        reset_hermes_home_override(token)


def test_late_publish_receipt_is_recorded_but_never_overrides_a_new_attempt(tmp_path):
    from plugins.operations.browser_evidence import record_step, steps
    store, _ = setup_store(tmp_path)
    identity = store.reserve_action({'kind': 'publish', 'account_id': 'me', 'target': 'draft', 'content': {'title': '图', 'body': '文'}}, 1)
    command = store.claim('desktop')
    event = {'sequence': 1, 'name': 'receipt', 'phase': 'started'}
    record_step(store, command['id'], 'desktop', event)
    with store.connection() as db:
        db.execute('UPDATE commands SET expires=? WHERE id=?', (time.time() - 1, command['id']))
    assert store.command(command['id'])['state'] == 'unknown'
    record_step(store, command['id'], 'desktop', {**event, 'phase': 'completed', 'result': {'state': 'submitted'}})
    store.acknowledge(command['id'], 'desktop', {'state': 'submitted', 'evidence': '迟到的平台回执'})
    store.acknowledge(command['id'], 'desktop', {'state': 'submitted', 'evidence': '迟到的平台回执'})
    assert json.loads(store.snapshot()['actions'][0]['result'])['late_receipt'] is True
    assert steps(store, identity)[-1]['late_evidence'] is True
    assert store.claim('desktop')['kind'] == 'verify'
    with pytest.raises(ValueError, match='结束'):
        record_step(store, command['id'], 'desktop', {**event, 'sequence': 2})
    service.resolve_action(store, identity, 'confirmed_not_published', '人工确认仅草稿')
    with pytest.raises(ValueError, match='过期|匹配'):
        store.acknowledge(command['id'], 'desktop', {'state': 'published', 'evidence': '另一条旧回执'})


def test_concurrent_manual_checks_share_one_readonly_command(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store)
    def check(_):
        return request_check(Store(store.path), identity)['command_id']
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(check, range(2)))
    assert ids[0] == ids[1]
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='verify'").fetchone()[0] == 1


def test_legacy_upload_check_failure_is_reconciled_only_with_the_matching_submit_trace(tmp_path):
    from plugins.operations.publication_attempts import retryable
    store, policy = setup_store(tmp_path)
    action = {'kind':'publish', 'account_id':'me', 'target':'upload-test', 'content':{'title':'稿件','body':'正文','asset_ids':[],'source_ids':[]}}
    ident = store.reserve_action(action, 1)
    cmd = store.claim('desktop')
    reason = '图片尚未完成上传或处理'
    store.acknowledge(cmd['id'], 'desktop', {'state':'unknown','submitted':True,'error':reason})
    check = store.claim('desktop')
    store.acknowledge(check['id'], 'desktop', {'state':'unknown','error_code':'PUBLICATION_NOT_VISIBLE'})
    with store.connection() as db:
        assert db.execute('SELECT state FROM actions WHERE id=?',(ident,)).fetchone()[0] == 'unknown'
    for phase in ('started','failed'):
        store.put('browser_step', {'command_id':cmd['id'],'sequence':5,'phase':phase,'name':'submit','error':'Error: ' + reason})
    reconcile_pending(store, policy, '2026-12-02')
    with store.connection() as db:
        row = dict(db.execute('SELECT * FROM actions WHERE id=?',(ident,)).fetchone())
        assert row['state'] == 'failed' and retryable(db, row)
        assert json.loads(row['result'])['submitted'] is False
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1


def test_expired_verify_finishes_once_and_retry_receipt_is_visible(tmp_path):
    from plugins.operations.action_details import detail
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store)
    old = store.claim('desktop')
    with store.connection() as db:
        db.execute('UPDATE commands SET expires=? WHERE id=?', (time.time()-1, old['id']))
    assert store.command(old['id'])['state'] == 'done'
    assert detail(store, identity)['tracking']['attempts'] == 1
    new = request_check(store, identity)['command_id']
    assert new != old['id'] and store.claim('desktop')['id'] == new
    store.acknowledge(new, 'desktop', {'state':'unknown','error_code':'PUBLICATION_NOT_VISIBLE',
                                      'publication':{'execution':'submitted','platform':'unknown','content':'unknown'}})
    view = detail(store, identity)
    assert view['tracking']['state'] == 'active' and view['tracking']['attempts'] == 2


def test_proven_pre_submission_stop_is_failed_without_platform_rejection(tmp_path):
    store, _ = setup_store(tmp_path)
    identity = store.reserve_action({'kind':'publish','account_id':'me','target':'stopped',
                                    'content':{'title':'稿件','asset_ids':[]}}, 1)
    cmd = store.claim('desktop')
    store.acknowledge(cmd['id'], 'desktop', {'state':'unknown','submitted':False,'dispatch_state':'read_only'})
    row = store.snapshot()['actions'][0]
    assert row['id'] == identity and row['state'] == 'failed'
    assert json.loads(row['result'])['error_code'] == 'NOT_SUBMITTED'


def test_old_checking_tracker_uses_finished_negative_receipt_once(tmp_path):
    from plugins.operations.action_details import detail
    from plugins.operations.review_queue import accept, mark_running
    from plugins.operations.review_recovery import TIMEOUT
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store)
    verify = store.claim('desktop')
    with store.connection() as db:
        cmd = db.execute('SELECT * FROM commands WHERE id=?', (verify['id'],)).fetchone()
        accept(db, cmd, TIMEOUT)
        mark_running(db, cmd)
        receipt = {'state':'submitted', 'error_code':'PUBLICATION_NOT_VISIBLE',
                   'publication':{'execution':'submitted','platform':'unknown','content':'unknown'}}
        db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (encoded(receipt), cmd['id']))
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,'browser_step',?)", (
            '2026-12-03T07:40:57+00:00', encoded({'command_id':cmd['id'], 'name':'execution','phase':'failed'})))
    first = detail(store, identity)
    assert first['issue']['title'] == '核对已结束：未找到目标笔记'
    assert first['tracking']['state'] not in ('checking', 'queued')
    assert first['tracking']['checked_at'] == '2026-12-03T07:40:57+00:00'
    assert detail(store, identity)['tracking'] == first['tracking']
    assert request_check(store, identity)['command_id'] != verify['id']


@pytest.mark.parametrize('observed', ['me', 'other'])
def test_republish_rechecks_interrupted_browser_before_queueing(tmp_path, monkeypatch, observed):
    from plugins.operations.execution_pause import block
    store, _ = setup_store(tmp_path)
    action = {'kind': 'publish', 'account_id': 'me', 'target': 'upload',
              'content': {'title': '初稿', 'body': '正文', 'asset_ids': [], 'source_ids': []}}
    identity = store.reserve_action(action, 1)
    first = store.claim('desktop')
    store.acknowledge(first['id'], 'desktop', {'state': 'blocked', 'error_code': 'BROWSER_UNAVAILABLE',
                      'error': '网页执行窗口中断', 'submitted': False, 'dispatch_state': 'read_only'})
    assert block(store)['cause_command_id'] == first['id']
    probes = []
    def inspect(owner, kind, payload):
        assert kind == 'account' and payload['resume_probe']
        probes.append(kind)
        with owner.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1
        return {'state': 'logged_in', 'account_id': observed}
    monkeypatch.setattr('plugins.operations.workflow.browser', inspect)
    if observed == 'me':
        command = service.retry_action(store, identity)
        assert store.claim('desktop')['id'] == command and not block(store)
        with pytest.raises(ValueError):
            service.retry_action(store, identity)
    else:
        with pytest.raises(ValueError, match='账号'):
            service.retry_action(store, identity)
        assert block(store)
        with store.connection() as db:
            assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1
    assert probes == ['account']


def test_each_retry_probes_after_another_publications_verify_timeout(tmp_path, monkeypatch):
    from plugins.operations.execution_pause import block
    store, _ = setup_store(tmp_path)
    target, _, _ = submit(store, 'first')
    service.resolve_action(store, target, 'confirmed_not_published', '未发布')
    other, _, _ = submit(store, 'second')
    verify = store.claim('desktop')
    assert verify['payload']['verification_action_id'] == other
    store.acknowledge(verify['id'], 'desktop', {'state': 'blocked', 'submitted': False, 'dispatch_state': 'read_only',
                      'error_code': 'BROWSER_UNAVAILABLE', 'error': '网页取证超时'})
    assert block(store)['cause_command_id'] == verify['id']
    accounts = iter(['other-account', 'me'])

    def inspect(owner, kind, payload):
        assert kind == 'account' and payload['retry_action_id'] == target
        return {'state': 'logged_in', 'account_id': next(accounts)}

    monkeypatch.setattr('plugins.operations.workflow.browser', inspect)
    with pytest.raises(ValueError, match='账号'):
        service.retry_action(store, target)
    assert block(store)
    from plugins.operations.content_library import listing
    failed = listing(store, filter='published', status='failed', compact=True)['actions']
    assert '账号' in next(item['retry_error'] for item in failed if item['id'] == target)
    queued = service.retry_action(store, target)
    assert not block(store) and store.claim('desktop')['id'] == queued
    with pytest.raises(ValueError):
        service.retry_action(store, target)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish' AND action_id=?", (target,)).fetchone()[0] == 2
        assert db.execute("SELECT state FROM actions WHERE id=?", (other,)).fetchone()[0] in ('submitted', 'unknown')


@pytest.mark.parametrize('previous_error', [None, 'ACCOUNT_CHANGED', 'AUTH_REQUIRED', 'COMMAND_EXPIRED',
                                            'VERIFICATION_REQUIRED', 'BROWSER_UNAVAILABLE', 'SYSTEM_SUSPENDED'])
def test_publish_retry_always_executes_same_fresh_sequence(tmp_path, monkeypatch, previous_error):
    from plugins.operations.execution_pause import set_block
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store, 'retry-whole-post')
    service.resolve_action(store, identity, 'confirmed_not_published', '人工确认未发布')
    if previous_error:
        with store.connection() as db:
            set_block(store, db, {'error_code': previous_error, 'submitted': False, 'error': '过去的错误'})
    original = Store.command
    steps = []

    def desktop(owner, cmd_id):
        command = owner.claim('viewer')
        assert command['id'] == cmd_id and command['kind'] == 'account'
        steps.append(command['kind'])
        owner.acknowledge(cmd_id, 'viewer', {'state': 'logged_in', 'account_id': 'me'})
        return original(owner, cmd_id)

    monkeypatch.setattr(Store, 'command', desktop)
    retry_id = service.retry_action(store, identity)
    publish = store.claim('viewer')
    assert publish['id'] == retry_id
    assert steps + [publish['kind']] == ['account', 'publish']
    assert publish['payload']['target'] == 'retry-whole-post'
    store.acknowledge(retry_id, 'viewer', {'state': 'published', 'evidence': '模拟发布成功'})
    with store.connection() as db:
        assert db.execute('SELECT state FROM actions WHERE id=?', (identity,)).fetchone()[0] == 'published'


def test_legacy_debug_retry_reports_missing_approval_before_queue_and_at_dispatch(tmp_path):
    from plugins.operations.action_details import detail
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store)
    service.resolve_action(store, identity, 'confirmed_not_published', '人工核对未发布')
    with store.connection() as db:
        db.execute("UPDATE actions SET data=json_set(data,'$.manual_run_id','debug:old') WHERE id=?", (identity,))
        before = db.execute('SELECT count(*) FROM commands').fetchone()[0]
    with pytest.raises(ValueError, match='稿件已变化或不存在'):
        service.retry_action(store, identity)
    with store.connection() as db:
        assert db.execute('SELECT count(*) FROM commands').fetchone()[0] == before
        db.execute("UPDATE actions SET state='queued' WHERE id=?", (identity,))
        db.execute("INSERT INTO commands SELECT 'legacy-retry',id,'publish',data,'queued',NULL,?,'{}' FROM actions WHERE id=?",
                   (time.time()+120, identity))
    assert store.claim('desktop') is None
    receipt = store.command('legacy-retry')['result']
    assert receipt['submitted'] is False and '缺少人工审核记录' in receipt['error']
    view = detail(store, identity)
    assert view['state'] == 'cancelled' and view['issue']['kind'] == 'not_executed'
    assert view['manual_history']


@pytest.mark.parametrize('found', [False, True])
def test_manual_failure_stops_automatic_checks_but_allows_one_explicit_read(tmp_path, found):
    from plugins.operations.action_details import detail
    store, policy = setup_store(tmp_path)
    identity, _, _ = submit(store)
    stale = store.claim('desktop')
    service.resolve_action(store, identity, 'confirmed_not_published', '人工确认未发布')
    reconcile_pending(store, policy, '2026-12-05')
    requested = request_check(store, identity)['command_id']
    assert requested != stale['id']
    assert request_check(store, identity)['command_id'] == requested
    positive = {'state': 'published', 'evidence': '详情核对一致', 'note_id': 'verified',
                'publication': {'execution': 'verified', 'platform': 'published', 'content': 'matched'}}
    store.acknowledge(stale['id'], 'desktop', positive)
    assert detail(store, identity)['state'] == 'confirmed_not_published'
    assert store.claim('desktop')['id'] == requested
    store.acknowledge(requested, 'desktop', positive if found else {'state':'unknown', 'error':'只读核对超时'})
    view = detail(store, identity)
    assert view['state'] == ('published' if found else 'confirmed_not_published')
    assert view['tracking']['next_check_at'] is None
    assert len(view['manual_history']) == 1
    reconcile_pending(store, policy, '2026-12-05')
    assert store.claim('desktop') is None
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1


def test_retry_is_in_progress_once_while_account_check_waits(tmp_path, monkeypatch):
    from plugins.operations.content_library import listing
    store, _ = setup_store(tmp_path)
    identity, _, _ = submit(store)
    service.resolve_action(store, identity, 'confirmed_not_published', '未发布')

    def probe(owner, kind, payload):
        assert kind == 'account'
        # The HTTP request already owns the card before the account command exists.
        with pytest.raises(ValueError, match='进行中'):
            service.retry_action(owner, identity)
        cmd = owner.enqueue(kind, payload)
        def page(status):
            return listing(owner, filter='published', status=status, compact=True)['actions']
        assert page('failed') == []
        assert page('in_progress')[0]['queue_phase'] == 'account_queued'
        with pytest.raises(ValueError, match='进行中'):
            service.retry_action(owner, identity)
        assert owner.claim('desktop')['id'] == cmd
        assert page('in_progress')[0]['queue_phase'] == 'account_running'
        receipt = {'state': 'logged_in', 'account_id': 'me'}
        owner.acknowledge(cmd, 'desktop', receipt)
        return receipt
    monkeypatch.setattr('plugins.operations.workflow.browser', probe)
    service.retry_action(store, identity)
    row, = listing(store, filter='published', status='in_progress', compact=True)['actions']
    assert row['queue_phase'] == 'publish_queued'

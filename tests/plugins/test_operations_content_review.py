"""Human approval authorizes exactly one version; debug requires an already approved, due version."""
from tests.plugins.operations_support import mock_content_model
from copy import deepcopy
from datetime import datetime, UTC, timedelta
from io import BytesIO
import json

from PIL import Image
import pytest

from plugins.operations import content, content_release, workflow
from plugins.operations.content_runs import generate
from plugins.operations.policy import DEFAULT, local_day
from plugins.operations.store import Store, encoded
from tests.plugins.operations_support import prepare_materials


@pytest.fixture
def manuscript(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('development:\n  operations_debug: true\n')
    from tests.plugins.operations_support import install_test_designer
    install_test_designer(monkeypatch)
    store = Store()
    policy = deepcopy(DEFAULT)
    policy.update(image_mode='basic', enabled=True, topic='步行路线', goal='可核对的路线指南', account_id='me')
    policy['modules'].update(content=True, topics=True, organize=True, publish=True)
    policy['allowed']['publish'] = False
    store.configure(policy, 0)
    day = local_day(policy)
    store.put('source', {'day': day, 'scope_topic': policy['topic'], 'text': '路线开放时间为九点',
                        'state': 'read', 'title': '路线信息', 'url': 'https://example.org/walk'}, 'source')
    prepare_materials(store, policy, day, monkeypatch)
    from plugins.operations import topics
    monkeypatch.setattr(topics, 'generate', lambda *_: {'topics': [{'title': '步行路线', 'source_ids': ['source']}]})
    mock_content_model(monkeypatch, lambda *_: {'title': '步行路线', 'body': '路线开放时间为九点。', 'source_ids': ['source'], 'asset_ids': []})
    monkeypatch.setattr(content, 'check_content', lambda *_a, **_kw: {'pass': True, 'reason': '来源可核对'})
    request = {'version': 1, 'request_id': 'complete'}
    result = generate(store, request)
    assert result['state'] == 'completed', result
    assert generate(store, request) == result
    return store, policy, day, store.objects('content')[0]


def approve(store, draft):
    body = {'version': 1, 'content_revision': content_release.fingerprint(draft), 'expected_revision': 0}
    release = content_release.review(store, draft['id'], body)
    return datetime.fromisoformat(release['publish_at']), body, release


def desktop(store, monkeypatch, *, state='published'):
    original = Store.command
    seen = []
    def receive(self, identity):
        command = self.claim('test-desktop')
        assert command and command['id'] == identity
        seen.append(command)
        result = {'state': 'logged_in', 'account_id': 'me'} if command['kind'] == 'account' else {'state': state, 'evidence': '模拟平台核对回执'}
        self.acknowledge(identity, 'test-desktop', result)
        return original(self, identity)
    monkeypatch.setattr(Store, 'command', receive)
    store.claim('test-desktop', busy=True)
    return seen


def test_complete_cover_waits_for_review_then_scheduled_tick_publishes_exactly_once(manuscript, monkeypatch):
    store, policy, day, draft = manuscript
    from plugins.operations.publication_snapshot import asset_bytes
    raw = asset_bytes(store.objects('asset')[0])
    assert Image.open(BytesIO(raw)).size == (1080, 1440)
    assert draft['state'] == 'pending_review' and draft['ready']
    from plugins.operations.outcomes import StageSkipped
    with pytest.raises(StageSkipped, match='人工审核'):
        workflow.publish(store, policy, day, 1)
    due, body, approval = approve(store, draft)
    with pytest.raises(ValueError, match='排期已变化'):
        content_release.review(store, draft['id'], body)
    seen = desktop(store, monkeypatch)
    from plugins.operations.runtime import tick
    tick(store, due - timedelta(seconds=1), scheduled=True)
    assert not seen
    # A newly opened store simulates loading the durable schedule after a restart.
    reopened = Store(store.path, workspace=store.workspace, scope=store.scope)
    tick(reopened, due + timedelta(seconds=1), scheduled=True)
    assert len(seen) == 1
    assert seen[0]['payload']['content']['id'] == draft['id']
    assert seen[0]['payload']['release_revision'] == approval['revision']
    assert not store.policy()[1]['allowed']['publish']
    tick(store, due + timedelta(seconds=2), scheduled=True)
    assert len(seen) == 1


@pytest.mark.parametrize('change', ['cancel', 'content', 'source', 'rules'])
def test_changed_or_cancelled_approval_never_submits(manuscript, monkeypatch, change):
    store, policy, _, draft = manuscript
    due, _, approval = approve(store, draft)
    if change == 'cancel':
        content_release.cancel(store, draft['id'], approval['revision'])
    elif change == 'rules':
        store.configure({**policy, 'goal': '新的目标'}, 1)
    else:
        kind, identity = ('content', draft['id']) if change == 'content' else ('source', 'source')
        with store.connection() as db:
            row = json.loads(db.execute('SELECT data FROM objects WHERE kind=? AND id=?', (kind, identity)).fetchone()[0])
            row['body' if change == 'content' else 'text'] = '修改后的内容'
            db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(row), identity))
    seen = desktop(store, monkeypatch)
    from plugins.operations.runtime import tick
    tick(store, due + timedelta(seconds=1), scheduled=True)
    assert not seen


@pytest.mark.parametrize('mode', ['quick', 'normal'])
def test_debug_reviews_and_publishes_without_granting_normal_automation(manuscript, monkeypatch, mode):
    store, _, _, draft = manuscript
    seen = desktop(store, monkeypatch)
    from devtools.operations_debug import execute
    body = {'task': 'publish', 'version': 1, 'mode': mode, 'request_id': 'debug-publish'}
    if mode == 'quick':
        body['external_actions'] = 'execute_once'
    result = execute(body)
    assert result['state'] == 'skipped', result
    assert not seen and not store.objects('content_release')
    due, _, approval = approve(store, draft)
    result = execute({**body, 'request_id':'not-due'})
    assert result['state'] == 'skipped' and not seen
    monkeypatch.setattr(Store, 'execution_now', due + timedelta(seconds=1), raising=False)
    ready = {**body, 'request_id':'approved-due'}
    result = execute(ready)
    assert result['state'] == 'completed', result
    assert len(seen) == 1 and seen[0]['payload']['content']['id'] == draft['id']
    assert seen[0]['payload']['release_revision'] == approval['revision']
    assert store.objects('content_release')[0]['state'] == 'published'
    assert seen[0]['payload']['debug_authorization']
    assert execute(ready) == result and len(seen) == 1
    assert not store.policy()[1]['allowed']['publish']


def test_review_http_requires_authentication_and_owning_topic(manuscript, monkeypatch):
    from starlette.testclient import TestClient
    from hermes_cli import web_server
    from plugins.operations import runtime
    store, _, _, draft = manuscript
    monkeypatch.setattr(runtime, 'ensure_schedule', lambda *_: 'schedule')
    scope = {'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}
    body = {'version': 1, 'content_revision': content_release.fingerprint(draft), 'expected_revision': 0}
    with TestClient(web_server.app) as client:
        path = f"/api/plugins/operations/content/{draft['id']}/approve"
        assert client.post(path, params=scope, json=body).status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.post(path, params={**scope, 'topic_id': 'foreign'}, json=body).status_code == 404
        result = client.post(path, params=scope, json=body)
        assert result.status_code == 200, result.text
        assert result.json()['state'] == 'scheduled'
        assert client.post(path, params=scope, json=body).status_code == 400


def test_generated_cover_does_not_invalidate_pending_draft_reuse(manuscript, monkeypatch):
    store, policy, day, draft = manuscript
    draft.update(review_pending=True, ready=False)
    with store.connection() as db:
        db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(draft), draft['id']))
    mock_content_model(monkeypatch, lambda *_: pytest.fail('已保存的草稿不应因新封面重新生成正文'))
    result = content.produce_content(store, policy, day, 1)
    assert result['content_id'] == draft['id']
    assert len(store.objects('content')) == 1


def test_unknown_scheduled_result_requires_manual_reconciliation_before_retry(manuscript, monkeypatch):
    from plugins.operations import service
    from plugins.operations.runtime import tick
    store, _, _, draft = manuscript
    due, _, _ = approve(store, draft)
    seen = desktop(store, monkeypatch, state='unknown')
    tick(store, due + timedelta(seconds=1), scheduled=True)
    assert len(seen) == 1
    identity = store.snapshot()['actions'][0]['id']
    with pytest.raises(ValueError, match='先核对'):
        service.retry_action(store, identity)
    service.resolve_action(store, identity, 'confirmed_not_published', '人工核对平台笔记列表，确认此稿没有发布')
    command = service.retry_action(store, identity)
    assert store.claim('test-desktop')['id'] == command
    assert len(store.snapshot()['actions']) == 1

def test_legacy_debug_publish_and_automatic_schedule_cannot_use_debug_permission(manuscript):
    from plugins.operations.publication_plan import scheduled_release
    from plugins.operations.outcomes import StageSkipped
    store, policy, _, draft = manuscript
    due, _, release = approve(store, draft)
    store.execution_now = due + timedelta(seconds=1)
    action = {'kind':'publish','account_id':'me','content':draft,'manual_run_id':'debug:old'}
    with store.connection() as db:
        assert not content_release.authorization(store, db, action, 1, policy)
        db.execute("UPDATE objects SET data=json_set(data,'$.reviewer','automatic') WHERE id=?", ('content-release:' + draft['id'],))
        assert not content_release.authorization(store, db, {**action,'release_revision':release['revision']}, 1, policy)
    with pytest.raises(StageSkipped, match='人工审核'):
        scheduled_release(store, human_only=True)


def test_manual_reschedule_keeps_approval_and_rejects_stale_updates(manuscript):
    from plugins.operations import assistant_calendar
    from plugins.operations.manual_schedule import change
    store, _, _, draft = manuscript
    due, _, release = approve(store, draft)
    new_time = due + timedelta(days=1, minutes=17)
    with store.connection() as db:
        proposed = assistant_calendar.inspect(store, draft['id'], new_time.isoformat(), db)
    assert proposed['after'] == new_time.isoformat()
    body = {'expected_revision': release['revision'], 'content_revision': release['content_revision'],
            'publish_at': new_time.isoformat()}
    updated = change(store, draft['id'], body)
    assert datetime.fromisoformat(updated['publish_at']) == new_time
    assert updated['reviewer'] == release['reviewer'] and updated['revision'] == release['revision'] + 1
    with pytest.raises(ValueError, match='变化'):
        change(store, draft['id'], body)
    assert not store.objects('publication_snapshot')


def test_publish_now_targets_only_the_selected_approved_post(manuscript, monkeypatch):
    from plugins.operations.manual_schedule import publish_now
    store, _, _, draft = manuscript
    _, _, release = approve(store, draft)
    body = {'expected_revision': release['revision'], 'content_revision': release['content_revision']}
    with pytest.raises(ValueError, match='离线'):
        publish_now(store, draft['id'], body)
    other = {**draft, 'id': 'another-due-post', 'title': '另一篇已到期的稿件'}
    store.put('content', other, other['id'])
    approve(store, other)
    with store.connection() as db:
        earlier = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        db.execute("UPDATE objects SET data=json_set(data,'$.publish_at',?) WHERE id=?",
                   (earlier, 'content-release:' + other['id']))
    seen = desktop(store, monkeypatch)
    result = publish_now(store, draft['id'], body)
    assert result['state'] == 'published'
    assert [c['payload']['content']['id'] for c in seen] == [draft['id']]
    with pytest.raises(ValueError):
        publish_now(store, draft['id'], body)
    assert len(seen) == 1


def test_quota_change_keeps_human_schedule_but_enforces_shared_quota(manuscript):
    from plugins.operations.manual_schedule import change
    store, policy, _, draft = manuscript
    due, _, release = approve(store, draft)
    store.workspace.create('同账号主题', business=store.scope['business_id'])
    updated_policy = deepcopy(policy)
    updated_policy['limits']['publish'] += 1
    version = store.configure(updated_policy, 1)
    body = {'expected_revision': release['revision'], 'content_revision': release['content_revision'],
            'publish_at': (due + timedelta(days=2)).isoformat()}
    with store.connection() as db:
        account = store.scope['account']
        db.execute("INSERT INTO directory.charges VALUES (?,?,'publish',1,?,?)",
                   ('other', local_day(policy, due + timedelta(days=2)), store.scope['id'], account))
    with pytest.raises(ValueError, match='共享发布额度'):
        change(store, draft['id'], body)
    body['publish_at'] = (due + timedelta(days=3)).isoformat()
    moved = change(store, draft['id'], body)
    assert moved['reviewed_version'] == release['version'] and moved['version'] == version
    store.configure({**updated_policy, 'goal': '不同的目标'}, version)
    with pytest.raises(ValueError, match='重新审核'):
        change(store, draft['id'], {**body, 'expected_revision': moved['revision']})


def test_scheduled_tick_keeps_original_time_after_quota_change(manuscript):
    from plugins.operations.account_calendar import drain
    store, policy, _, draft = manuscript
    due, _, release = approve(store, draft)
    assert due == datetime.fromisoformat(release['reviewed_at']) + timedelta(minutes=5)
    updated = deepcopy(policy)
    updated['limits']['publish'] += 1
    version = store.configure(updated, 1)
    drain(store, due - timedelta(minutes=1))
    with store.connection() as db:
        saved = content_release.load(db, draft['id'])
    assert (saved['version'], saved['reviewed_version']) == (version, release['version'])
    assert (saved['state'], saved['publish_at'], saved['revision']) == ('scheduled', release['publish_at'], release['revision'])


@pytest.mark.parametrize(("topic_limit", "expected"), [(1, 1), (3, 2), (0, 0)])
def test_publish_now_checks_both_daily_limits(manuscript, monkeypatch, topic_limit, expected):
    from plugins.operations.account_calendar import configure
    from plugins.operations.manual_schedule import publish_now

    store, _, _, first = manuscript
    store.workspace.create('同账号主题', business=store.scope['business_id'])
    version, policy = store.policy()
    policy['limits']['publish'] = topic_limit
    version = store.configure(policy, version)
    configure(store, {'revision': 0, 'account': store.scope['account'], 'timezone': 'Asia/Shanghai',
                      'slots': ['10:00'], 'limit': 2})
    seen = desktop(store, monkeypatch)

    def publish(draft):
        release = content_release.review(store, draft['id'], {'version': version, 'expected_revision': 0,
                                         'content_revision': content_release.fingerprint(draft)})
        return publish_now(store, draft['id'], {'expected_revision': release['revision'],
                           'content_revision': release['content_revision']})

    for i in range(expected + 1):
        draft = {**first, 'title': f'稿件{i}', 'id': f'post-{i}'}
        store.put('content', draft, draft['id'])
        if i < expected:
            assert publish(draft)['state'] == 'published'
        else:
            with pytest.raises(ValueError, match='额度|上限'):
                publish(draft)
    assert len(seen) == expected


@pytest.mark.parametrize('verified_by', ['page', 'operator'])
@pytest.mark.parametrize('debug', [False, True])
def test_republish_unchanged_copy_after_nonpublication_check(manuscript, monkeypatch, verified_by, debug):
    from plugins.operations import service
    store, _, day, draft = manuscript
    account = 'me'
    data = {'kind': 'publish', 'content': draft, 'target': 'old', 'account_id': account}
    if debug:
        data.update(manual_run_id='debug:ended', debug_authorization='expired')
    result = {'publication': {'platform': 'unknown'}, 'last_check': {'error_code': 'PUBLICATION_NOT_VISIBLE',
              'manager_filters': ['已发布','审核中','未通过'], 'candidate_count': 0}}
    with store.connection() as db:
        db.execute("INSERT INTO actions VALUES ('old',?,1,'publish','old','unknown',?,?,?)",
                   (day, encoded(data), encoded(result), day))
    if verified_by == 'operator':
        service.resolve_action(store, 'old', 'confirmed_not_published', '人工确认未发布')
    monkeypatch.setattr('plugins.operations.workflow.browser', lambda *_: {'state':'logged_in', 'account_id':account})
    new = service.retry_action(store, 'old')
    command = store.claim('desktop')
    assert command['id'] == new and command['kind'] == 'publish'
    assert not command['payload'].get('manual_run_id') and not command['payload'].get('debug_authorization')
    assert store.policy()[1]['allowed']['publish'] is False
    store.acknowledge(new, 'desktop', {'state':'published', 'evidence':'模拟接收'})
    assert store.snapshot()['actions'][0]['state'] == 'published'

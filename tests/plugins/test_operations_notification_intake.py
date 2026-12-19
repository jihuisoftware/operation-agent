"""Read-only notifications share the actual inbox and do not dispatch replies."""
from fastapi import FastAPI
import pytest
from starlette.testclient import TestClient

from plugins.operations import messages, notification_intake
from plugins.operations.dashboard.message_api import router
from plugins.operations.dashboard.worker_api import router as workers
from plugins.operations.store import Store


@pytest.mark.parametrize('code', ['AUTH_REQUIRED', 'VERIFICATION_REQUIRED'])
def test_manual_sync_after_login_reads_notifications_without_resuming_publication(tmp_path, monkeypatch, code):
    from plugins.operations import execution_pause, login_status
    from plugins.operations.policy import local_day

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic='通知', goal='收件', account_id='')
    policy['modules'].update(dm=True, follow=False)
    policy['receive'] = {'reply': True, 'dm': False, 'follow': False}
    policy['receive_reactions'] = True
    store.configure(policy, version)
    store.claim('desktop', busy=True)
    run = store.start_run(local_day(policy), 'publish', '10:00', version + 1)
    pause = execution_pause.pause(store, {'error_code': code, 'error': '原发布暂停', 'submitted': True})
    store.finish_run(run, 'paused', pause['error'])
    login_status.observe(store, {'worker': 'desktop', 'platform': 'xiaohongshu', 'state': 'logged_in', 'account_id': 'me'})
    original = execution_pause.block(store)
    reads = []

    def read(owner, kind, payload):
        assert kind == 'account' and payload['resume_probe'] and payload['account_id'] == 'me'
        assert payload['readonly_inventory'] == 'notifications'
        command = owner.enqueue(kind, payload)
        assert owner.claim('desktop')['id'] == command
        source = payload['notification_source']
        reads.append(source)
        result = {'state': 'logged_in', 'account_id': 'me', 'notification_source': source,
                  'items': [{'id': 'sample-' + source, 'text': '已收到'}]}
        owner.acknowledge(command, 'desktop', result)
        return result

    monkeypatch.setattr(notification_intake, 'browser', read)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.post('/messages/sync-notifications', json={'platform': 'xiaohongshu'})
        assert response.status_code == 200, response.text
        assert response.json() == {'reply': 1, 'reaction': 1}
        assert client.get('/messages').json()['total'] == 2
    assert reads == ['reply', 'reaction']
    assert execution_pause.block(store) == original
    assert execution_pause.load(store, run)['state'] == 'paused'


@pytest.mark.parametrize('state, account', [('logged_in', 'other'), ('logged_out', ''), ('verification', '')])
def test_manual_sync_rejects_wrong_or_unverified_account_after_pause(tmp_path, monkeypatch, state, account):
    from plugins.operations import execution_pause

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic='通知', goal='收件', account_id='me')
    policy['modules'].update(dm=True)
    policy['receive_reactions'] = True
    store.configure(policy, version)
    execution_pause.pause(store, {'error_code': 'AUTH_REQUIRED', 'error': '此前的登录中断'})

    def read(owner, kind, payload):
        assert kind == 'account' and payload['account_id'] == 'me'
        return {'state': state, 'account_id': account, 'notification_source': payload['notification_source'],
                'items': [{'id': 'other', 'text': '不可导入'}]}

    monkeypatch.setattr(notification_intake, 'browser', read)
    with pytest.raises(ValueError, match='账号|登录|验证'):
        notification_intake.sync(store)
    assert messages.listing(store, account_view=True)['total'] == 0
    assert execution_pause.block(store)['error_code'] == 'AUTH_REQUIRED'


def test_sync_lists_three_categories_and_preserves_direct_messages(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic='主题', goal='收件', account_id='me')
    policy['modules'].update(dm=True,follow=True)
    policy['receive']={'reply':True,'dm':False,'follow':True}
    store.configure(policy, version)
    messages.read_items(store, 'dm', 'me', [{'id': 'old', 'inbound': True}], auto=False, day='2026-11-27')

    calls = []

    def read(owner, kind, payload):
        assert kind == 'inbox' and owner.lease_token
        assert payload['notification_sources'] == ['reply', 'reaction', 'follow']
        command = owner.enqueue(kind, payload)
        assert owner.claim('desktop')['id'] == command
        calls.append(command)
        counts = {}
        for source in payload['notification_sources']:
            body = {'id': command, 'worker': 'desktop', 'source': source, 'account_id': 'me',
                    'items': [{'id': 'target', 'text': source, 'follows_me': source == 'follow'}]}
            assert client.post('/worker/notification-items', json={**body, 'worker': 'other'}).status_code == 400
            saved = client.post('/worker/notification-items', json=body)
            assert saved.status_code == 200, saved.text
            counts[source] = saved.json()['count']
        result = {'account_id': 'me', 'notification_counts': counts, 'failures': {}}
        owner.acknowledge(command, 'desktop', result)
        return result

    monkeypatch.setattr(notification_intake, 'browser', read)
    app = FastAPI()
    app.include_router(router)
    app.include_router(workers)
    with TestClient(app) as client:
        for _ in range(2):
            response = client.post('/messages/sync-notifications', json={})
            assert response.status_code == 200, response.text
            assert response.json() == {'reply': 1, 'reaction': 1, 'follow': 1}
        assert len(calls) == 2
        assert client.get('/messages').json()['total'] == 3
        assert client.get('/messages', params={'source':'dm'}).json()['items'] == []
        assert messages.listing(store,kind='dm')['total'] == 1
        for kind in ('reply', 'reaction', 'follow'):
            page = client.get('/messages', params={'source': kind}).json()
            assert [item['kind'] for item in page['items']] == [kind]


@pytest.mark.parametrize("paused", [False, True])
def test_one_queue_command_checkpoints_tabs_even_when_likes_fail(tmp_path, monkeypatch, paused):
    from plugins.operations import execution_pause, login_status

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="收件", goal="通知", account_id="", receive_reactions=True)
    policy["modules"].update(dm=True, follow=True)
    policy["receive"] = {"reply": True, "dm": False, "follow": True}
    store.configure(policy, version)
    store.claim("desktop", busy=True)
    if paused:
        execution_pause.pause(store, {"error_code": "AUTH_REQUIRED", "error": "历史发布暂停"})
    login_status.observe(store, {"worker": "desktop", "platform": "xiaohongshu", "state": "logged_in", "account_id": "me"})
    original = execution_pause.block(store)
    get_command = store.command
    commands = []

    def consume(identity):
        command = store.claim("desktop")
        assert command["id"] == identity
        assert command["kind"] == ("account" if paused else "inbox")
        assert command["payload"]["notification_sources"] == ["reply", "reaction", "follow"]
        commands.append(identity)
        body = {"id": identity, "worker": "desktop", "account_id": "me", "source": "reply",
                "items": [{"id": "message", "text": "评论"}]}
        assert client.post("/worker/notification-items", json={**body, "account_id": "other"}).status_code == 400
        assert client.post("/worker/notification-items", json=body).json() == {"count": 1}
        assert messages.listing(store, account_view=True)["total"] == 1
        follow = {**body, "source": "follow", "items": [{"id": "fan", "text": "关注", "follows_me": True}]}
        assert client.post("/worker/notification-items", json=follow).json() == {"count": 1}
        result = {"state": "logged_in", "account_id": "me", "notification_counts": {"reply": 1, "follow": 1},
                  "failures": {"reaction": "赞和收藏切换失败"}}
        store.acknowledge(identity, "desktop", result)
        assert client.post("/worker/notification-items", json=body).status_code == 400
        return get_command(identity)

    app = FastAPI()
    app.include_router(workers)
    monkeypatch.setattr(store, "command", consume)
    with TestClient(app) as client:
        assert notification_intake.sync(store) == {"reply": 1, "follow": 1, "warning": "赞和收藏切换失败"}
    assert len(commands) == 1 and execution_pause.block(store) == original
    assert messages.listing(store, account_view=True)["total"] == 2


def test_platform_order_crosses_pages_and_missing_platform_time_is_last(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    for day in range(28, 0, -1):
        messages.read_items(store, 'reply', 'me', [{'id': str(day), 'platform_time': f'2025-05-{day:02d}',
            'platform_time_sort': day}], auto=False, day='2026-11-27')
    messages.read_items(store, 'follow', 'me', [{'id': 'unknown', 'follows_me': True}], auto=False, day='2026-11-27')
    page = messages.listing(store, account_view=True)
    rest = messages.listing(store, before=page['next'], account_view=True)
    assert [r['target'] for r in page['items'] + rest['items']] == [str(n) for n in range(28, 0, -1)] + ['unknown']
    assert page['items'][0]['platform_time'] == '2025-05-28'
    assert not rest['items'][-1]['platform_time']


def test_platform_clock_prefers_timestamp_and_respects_date_precision():
    from datetime import datetime
    from plugins.operations.message_time import platform_fields

    now = datetime.fromisoformat('2026-01-02T12:17:00+08:00')
    def clock(label, exact=''):
        return platform_fields({'time_label': label, 'time_absolute': exact}, now)

    assert clock('昨天', '2026-01-01T03:25:00Z')['platform_time'] == '2026-01-01 11:25:00'
    assert clock('12-31')['platform_time'] == '2025-12-31'
    assert clock('2025-05-13')['platform_time'] == '2025-05-13'
    assert clock('昨天 9:06')['platform_time'] == '2026-01-01 09:06'
    assert clock('6小时前')['platform_time'] == '约 2026-01-02 06时'
    assert clock('') == {}


def test_receive_again_after_interrupted_read_keeps_account_interlock(tmp_path, monkeypatch):
    from plugins.operations.execution_pause import block
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic='通知', goal='收件', account_id='me')
    policy['modules'].update(dm=True,follow=True)
    policy['receive']={'reply':True,'dm':False,'follow':True}
    store.configure(policy, version)
    command = store.enqueue('inbox', {'kind': 'reaction', 'account_id': 'me', 'notification_source': 'reaction'})
    assert store.claim('viewer')['id'] == command
    store.acknowledge(command, 'viewer', {'state': 'blocked', 'error_code': 'BROWSER_UNAVAILABLE',
        'dispatch_state': 'read_only', 'submitted': False, 'error': '网页执行窗口中断'})
    existing = block(store)

    def read(owner, kind, payload):
        assert kind == 'account' and payload['resume_probe'] and payload['account_id'] == 'me'
        retry = owner.enqueue(kind, payload)
        assert owner.claim('viewer')['id'] == retry
        result = {'state': 'logged_in', 'account_id': 'me', 'notification_source': payload['notification_source'], 'items': []}
        owner.acknowledge(retry, 'viewer', result)
        return result

    monkeypatch.setattr(notification_intake, 'browser', read)
    assert notification_intake.sync(store) == dict.fromkeys(notification_intake.SOURCES, 0)
    assert block(store) == existing


def test_zhihu_sync_merges_three_sources_independently_of_xhs(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic='通知', goal='读取', account_id='xhs-user', notification_platforms=['zhihu'])
    policy['modules'].update(dm=True,follow=True)
    policy['receive']={'reply':True,'dm':False,'follow':True}
    store.configure(policy, version)
    messages.read_items(store, 'reply', 'xhs-user', [{'id': 'same', 'text': '原评论'}], auto=False, day='2026-11-27')

    def receive(owner, command, payload):
        assert command == 'account' and payload['readonly_inventory'] == 'zhihu_notifications'
        return {'notification_platform': 'zhihu', 'platform_identity': 'zhihu-user',
                'groups': {kind: [{'id': 'same', 'text': kind, 'time_label': '2026-11-26'}]
                           for kind in ('reply', 'reaction', 'follow')}}
    monkeypatch.setattr(notification_intake, 'browser', receive)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        for _ in range(2):
            result = client.post('/messages/sync-notifications', json={'platform': 'zhihu'})
            assert result.json() == {'reply': 1, 'reaction': 1, 'follow': 1}, result.text
        assert client.get('/messages').json()['total'] == 4
        xhs, = client.get('/messages', params={'platform': 'xiaohongshu'}).json()['items']
        assert (xhs['text'], xhs['platform']) == ('原评论', 'xiaohongshu')
        for source in ('reply', 'reaction', 'follow'):
            row, = client.get('/messages', params={'platform': 'zhihu', 'source': source}).json()['items']
            assert (row['kind'], row['platform'], row['platform_time']) == (source, 'zhihu', '2026-11-26')
            assert client.get('/messages/' + row['id']).json()['account'] == 'zhihu-user'

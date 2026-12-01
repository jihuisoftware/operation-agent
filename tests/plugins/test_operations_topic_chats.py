"""Theme chats bind on first send; transcript data and compression follow SessionDB."""
from fastapi import HTTPException
import pytest

from plugins.operations.dashboard.topic_chat_api import FirstMessage, chats, prepare, transcript
from plugins.operations.workspaces import Workspaces
from state.store import SessionDB


def test_topic_chats_scope_snapshot_and_history(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    directory = Workspaces()
    first = directory.create('新品')
    second = directory.create('新品')
    store = directory.store(first['business_id'], first['topic_id'])
    version, policy = store.policy()
    store.configure({**policy, 'goal': '介绍新品', 'audience': '老客户'}, version)
    with SessionDB() as db:
        for sid in ('a', 'b', 'ordinary'):
            db.create_session(sid, source='gui')
        db.append_message('ordinary', 'user', '普通会话')
    msg = FirstMessage(session_id='a', submission_id='submit-a')
    saved = prepare(msg, **first)
    assert '老客户' in saved['context']
    assert chats(**first)['items'] == []
    version, policy = store.policy()
    store.configure({**policy, 'audience': '新客户'}, version)
    assert prepare(msg, **first) == saved
    with pytest.raises(HTTPException, match='其他主题'):
        prepare(msg, **second)
    with pytest.raises(HTTPException, match='已有对话'):
        prepare(FirstMessage(session_id='ordinary', submission_id='taken'), **first)
    assert '新客户' in prepare(FirstMessage(session_id='b', submission_id='submit-b'), **first)['context']
    with SessionDB() as db:
        db.append_message('a', 'user', '选题讨论')
        db.append_message('b', 'user', '文案修改')
        db.append_message('b', 'assistant', '文案回复')
        db.set_session_title('b', '文案修改')
    assert prepare(FirstMessage(session_id='a', submission_id='next'), **first)['context'] is None
    assert [r['id'] for r in chats(**first)['items']] == ['b', 'a']
    assert chats(**second)['items'] == []
    with pytest.raises(HTTPException):
        transcript('b', **second, offset=0)
    directory.update_state('topics', first['topic_id'], 'archive')
    assert chats(**first)['archived']
    with pytest.raises(HTTPException, match='归档'):
        prepare(msg, **first)
    assert [m['content'] for m in transcript('b', **first, offset=0)['items']] == ['文案修改', '文案回复']


def test_history_tracks_compression_deletion_and_profile(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path / 'first'))
    scope = Workspaces().create('主题')
    with SessionDB() as db:
        db.create_session('original', source='gui')
        prepare(FirstMessage(session_id='original', submission_id='one'), **scope)
        db.append_message('original', 'user', '第一条')
        db.end_session('original', 'compression')
        db.create_session('next', source='gui', parent_session_id='original')
        db.append_message('next', 'assistant', '继续')
    row, = chats(**scope)['items']
    assert (row['id'], row['session_id']) == ('original', 'next')
    assert transcript('original', **scope, offset=0)['items'][0]['content'] == '第一条'
    with SessionDB() as db:
        db.delete_session('original')
    assert chats(**scope)['items'] == []
    monkeypatch.setenv('HERMES_HOME', str(tmp_path / 'second'))
    assert chats(**Workspaces().create('主题'))['items'] == []


def test_queued_chat_and_archiving_after_list_open(tmp_path, monkeypatch):
    from state.runtime import admit_session_input, begin_runtime_epoch
    from plugins.operations.dashboard.topic_chat_api import current_chat

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    directory = Workspaces()
    scope = directory.create('排期')
    with SessionDB() as db:
        db.create_session('queued', source='gui')
        epoch = begin_runtime_epoch(db, instance_id='test')
        body = FirstMessage(session_id='queued', submission_id='first')
        assert '运营目标' not in prepare(body, **scope)['context']
        assert chats(**scope)['items'] == []
        admit_session_input(db, epoch=epoch, principal_id='tester', session_id='queued',
                            request_id='first', payload={'text': '分析新品'})
        assert chats(**scope)['items'][0]['session_id'] == 'queued'
    directory.update_state('businesses', scope['business_id'], 'archive')
    assert current_chat('queued', **scope)['archived']


def test_topic_chat_http_rejects_mixed_owners_and_archived_drafts(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from hermes_cli import web_server

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('{}')
    directory = Workspaces()
    first = directory.create('门店')
    other = directory.create('门店')
    with SessionDB() as db:
        db.create_session('draft', source='gui')
    base = '/api/plugins/operations/topic-chats'
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        assert client.get(base, params=first).json() == {'items': [], 'archived': False}
        assert client.get(base, params={**first, 'topic_id': other['topic_id']}).status_code == 404
        body = {'session_id': 'draft', 'submission_id': 'message'}
        assert client.post(base + '/prepare', params=first, json=body).status_code == 200
        assert client.post(base + '/prepare', params=other, json=body).status_code == 409
        with SessionDB() as db:
            db.append_message('draft', 'user', '新品讨论')
        directory.rename('topics', first['topic_id'], '会员')
        directory.update_state('businesses', first['business_id'], 'pause')
        assert client.get(base + '/draft', params=first).json()['id'] == 'draft'
        directory.update_state('topics', first['topic_id'], 'archive')
        assert client.get(base + '/draft/history', params=first).json()['items'][0]['content'] == '新品讨论'
        assert client.post(base + '/prepare', params=first, json=body).status_code == 409

"""A preference is an editorial decision, scoped to one platform, account and topic."""
import pytest
from fastapi.testclient import TestClient

from plugins.operations import content, content_edits, model, writing_preferences as prefs
from plugins.operations.store import Store
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.test_operations_content_writer import setup, draft, response
from tests.plugins.operations_support import editorial_outline, mock_writing_session


def save(store, **changes):
    previous = prefs.catalog(store, 'xiaohongshu')
    return prefs.update(store, {**previous, 'action': 'save', 'values': {**previous['values'], **changes}})


def test_scoped_api_preview_and_version_restore(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    from hermes_cli import web_server as ws
    store = Store()
    directory = store.workspace
    query = {'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}
    path = '/api/plugins/operations/writing-preferences'
    calls = []

    def generate(_store, policy, day, instruction, data, **options):
        assert options['manual'] and options['evidence_only']
        calls.append(data)
        if '素材' in data:
            return {'title': '一杯咖啡', 'body': '怎么这么香？'}
        return {'values': {**data['当前偏好'], 'length': '简短几句'}, 'reason': '适合分享小事'}

    monkeypatch.setattr(model, 'generate', generate)
    with TestClient(ws.app) as client:
        assert client.get(path, params=query).status_code == 401
        client.headers[ws._SESSION_HEADER_NAME] = ws._SESSION_TOKEN
        before = client.get(path, params=query).json()
        assert not calls
        base = {k: before[k] for k in ('platform', 'stamp', 'values')}
        proposal = client.post(path + '/generate', params=query, json={**base, 'mode': 'suggest'})
        assert proposal.status_code == 200, proposal.text
        chosen = proposal.json()['values']
        assert chosen['length'] == '简短几句'
        preview = client.post(path + '/generate', params=query, json={**base, 'mode': 'preview', 'values': chosen, 'seed': '咖啡'})
        assert preview.json()['body'] == '怎么这么香？'
        assert not store.objects('content') and not store.objects('writing_draft')
        assert client.get(path, params=query).json()['revision'] == 0
        change = {**base, 'action': 'save', 'values': chosen}
        saved = client.put(path, params=query, json=change).json()
        assert saved['revision'] == 1
        assert client.put(path, params=query, json=change).status_code == 409
        assert client.get(path, params={**query, 'platform': 'zhihu'}).json()['revision'] == 0
        other = directory.create('其他主题', business=query['business_id'])
        assert client.get(path, params=other).json()['revision'] == 0
        assert client.put(path, params=other, json=change).status_code == 409
        restored = client.put(path, params=query, json={**base, 'stamp': saved['stamp'], 'action': 'restore', 'revision': 0})
        assert restored.json()['values'] == before['values']
        assert restored.json()['revision'] == 2
        assert len(calls) == 2


def test_approved_preferences_are_frozen_per_article(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    save(store, length='简短几句')
    turns = []

    def provider(**kwargs):
        import json
        data = json.loads(kwargs['messages'][1]['content'])
        turns.append(data['writing_skill']['length'])
        if data['writing_stage'] == 'writing_outline':
            if len(turns) == 1:
                save(store, length='详细展开')
            return response(editorial_outline(data))
        return response(draft())

    mock_writing_session(monkeypatch, provider)
    first = content.produce_content(store, policy, day, 1)
    second = content.produce_content(store, policy, day, 1)
    assert first['content_id'] != second['content_id']
    assert turns == ['简短几句', '简短几句', '详细展开', '详细展开']
    assert {r['writing_skill']['revision'] for r in store.objects('content')} == {1, 2}


def test_edits_are_suggestions_until_accepted(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    skill = prefs.snapshot(store, store.policy()[1])
    for i in range(3):
        ai = {'title': '咖啡', 'body': '这杯咖啡的味道很好。你们喜欢吗？', 'writing_skill': skill,
              'production_input': 'sample'}
        key = store.put('content', ai)
        with store.connection() as db:
            content_edits.write(db, key, ai, {'title': '咖啡', 'body': '好香。', 'writing_draft_id': 'my-edit'})
    current = prefs.catalog(store, 'xiaohongshu')
    assert current['revision'] == 0 and len(current['suggestions']) == 2
    assert not prefs.catalog(store, 'zhihu')['suggestions']
    first, second = current['suggestions']
    accepted = prefs.update(store, {**current, 'action': 'accept', 'suggestion': first['id']})
    assert accepted['values']['length'] == '简短几句'
    with pytest.raises(DraftConflict):
        prefs.update(store, {**current, 'action': 'accept', 'suggestion': second['id']})
    dismissed = prefs.update(store, {**accepted, 'action': 'ignore', 'suggestion': second['id']})
    assert dismissed['suggestions'] == [] and dismissed['revision'] == 1


def test_switching_platform_accounts_invalidates_an_open_editor_and_a_live_recommendation(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()

    def bind(user):
        with store.connection() as db:
            db.execute("UPDATE directory.accounts SET identity=? WHERE id=?", (user, store.scope['account']))

    bind('first')
    original = save(store, notes='喜欢具体的细节')
    bind('second')
    other = prefs.catalog(store, 'xiaohongshu')
    assert other['revision'] == 0 and other['history'] == [] and not other['values']['notes']
    with pytest.raises(DraftConflict):
        prefs.update(store, {**original, 'action': 'save'})
    from plugins.operations import writing_learning

    def change_while_waiting(*args, **kwargs):
        bind('first')
        return {'values': other['values']}

    monkeypatch.setattr(model, 'generate', change_while_waiting)
    with pytest.raises(DraftConflict):
        writing_learning.generate(store, {**other, 'mode': 'suggest'})
    assert prefs.catalog(store, 'xiaohongshu')['values'] == original['values']


def test_bad_recommendations_and_model_failures_preserve_human_preferences(tmp_path, monkeypatch):
    from plugins.operations import writing_learning
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    value = save(store, avoid='跟风口号')
    request = {**value, 'mode': 'suggest'}
    monkeypatch.setattr(model, 'generate', lambda *a, **kw: {'values': {**value['values'], 'publish': True}})
    with pytest.raises(ValueError):
        writing_learning.generate(store, request)
    monkeypatch.setattr(model, 'generate', lambda *a, **kw: {'values': {**value['values'], 'avoid': ''}})
    assert writing_learning.generate(store, request)['values']['avoid'] == '跟风口号'
    assert prefs.catalog(store, 'xiaohongshu')['revision'] == 1

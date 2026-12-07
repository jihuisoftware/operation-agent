"""Budget settings use authenticated profile/topic routing and reject stale saves."""
import uuid
from starlette.testclient import TestClient


def test_budget_http_persists_shared_settings_and_rejects_foreign_scope(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('{}')
    from hermes_cli import web_server
    with TestClient(web_server.app) as client:
        base = '/api/plugins/operations'
        assert client.get(base + '/model-budget').status_code in (401, 403)
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        scope = client.post(base + '/workspaces', json={'action': 'create', 'name': '预算主题', 'folder': str(tmp_path.parent / (tmp_path.name + '-预算主题')), 'request_id': str(uuid.uuid4())}).json()
        response = client.get(base + '/model-budget', params=scope)
        assert response.status_code == 200, response.text
        before = response.json()
        assert before['config']['tokens'] == 20_000_000
        assert client.get(base + '/model-budget/topic', params=scope).json()['config']['tokens'] == 10_000_000
        body = {'version': before['version'], 'config': {'mode': 'tokens', 'calls': 200, 'tokens': 50000}}
        saved = client.put(base + '/model-budget', params=scope, json=body)
        assert saved.status_code == 200, saved.text
        assert client.get(base + '/model-budget', params=scope).json()['config'] == body['config']
        assert client.put(base + '/model-budget', params=scope, json=body).status_code == 400
        assert client.get(base + '/model-budget', params={**scope, 'topic_id': 'foreign'}).status_code == 404
        invalid = {**body, 'version': saved.json()['version'], 'config': {**body['config'], 'tokens': -1}}
        assert client.put(base + '/model-budget', params=scope, json=invalid).status_code == 400
        policy = client.get(base + '/policy', params=scope).json()
        policy['policy'].update(model_budget_mode='tokens', model_tokens=20000, model_calls=200)
        assert client.put(base + '/policy', params=scope, json=policy).status_code == 200
        reloaded = client.get(base + '/policy', params=scope).json()['policy']
        assert (reloaded['model_budget_mode'], reloaded['model_tokens'], reloaded['model_calls']) == ('tokens', 20000, 200)
        assert client.get(base + '/model-budget', params=scope).json()['config'] == body['config']
        unlimited = {'version': saved.json()['version'], 'config': {'tokens': None}}
        assert client.put(base + '/model-budget', params=scope, json=unlimited).status_code == 200
        assert client.get(base + '/model-budget', params=scope).json()['config']['tokens'] is None


def test_topic_budget_requires_correct_scope_and_does_not_change_siblings(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('{}')
    from hermes_cli import web_server
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = '/api/plugins/operations'
        url = base + '/model-budget/topic'
        first = client.post(base + '/workspaces', json={'action': 'create', 'name': '甲', 'folder': str(tmp_path.parent / (tmp_path.name + '-甲')), 'request_id': str(uuid.uuid4())}).json()
        second = client.post(base + '/workspaces', json={'action': 'create', 'name': '乙', 'folder': str(tmp_path.parent / (tmp_path.name + '-乙')), 'request_id': str(uuid.uuid4())}).json()
        shared = client.get(base + '/model-budget', params=second).json()
        sibling = client.get(url, params=second).json()
        assert client.get(url).status_code >= 400
        assert client.get(url, params={**first, 'topic_id': second['topic_id']}).status_code == 404
        before = client.get(url, params=first).json()
        for limit in (0, None, 2_500_000):
            body = {'version': before['version'], 'config': {'tokens': limit}}
            saved = client.put(url, params=first, json=body)
            assert saved.status_code == 200, saved.text
            assert saved.json()['config'] == body['config']
            assert client.put(url, params=first, json=body).status_code == 400
            before = saved.json()
        assert client.get(url, params=second).json() == sibling
        assert client.get(base + '/model-budget', params=second).json() == shared
        assert client.post(base + '/workspaces', json={'action': 'archive', 'kind': 'topics', 'id': first['topic_id']}).status_code == 200
        assert client.get(url, params=first).json() == before
        assert client.put(url, params=first, json=before).status_code == 409

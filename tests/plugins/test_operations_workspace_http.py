"""Scope validation is enforced on reads, exports and writes by the private API."""
import base64
import hashlib
import uuid
from starlette.testclient import TestClient


def test_scoped_http_requires_an_unambiguous_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('{}')
    from hermes_cli import web_server
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = '/api/plugins/operations'
        first = client.post(base + '/workspaces', json={'action': 'create', 'name': '甲', 'folder': str(tmp_path.parent / (tmp_path.name + '-甲')), 'request_id': str(uuid.uuid4())}).json()
        second = client.post(base + '/workspaces', json={'action': 'create', 'name': '乙', 'folder': str(tmp_path.parent / (tmp_path.name + '-乙')), 'request_id': str(uuid.uuid4())}).json()
        for action in ('pause', 'resume'):
            assert client.post(base + '/workspaces', json={'action': action, 'kind': 'profile'}).status_code == 400
        for scope in (first, second):
            assert client.get(base + '/policy', params=scope).status_code == 200
        assert client.get(base + '/policy', params={'business_id': first['business_id'], 'topic_id': second['topic_id']}).status_code == 404
        assert client.get(base + '/policy', params={'topic_id': first['topic_id']}).status_code == 404
        assert client.get(base + '/policy').status_code == 404
        from plugins.operations.workspaces import Workspaces
        directory = Workspaces()
        directory.store(first['business_id'], first['topic_id']).put('source', {'title': '甲资料', 'text': '公开正文', 'url': 'https://example.org/a'}, 'only-first')
        assert not client.get(base + '/sources', params=second).json()['items']
        assert client.post(base + '/workspaces/reference', params=second, json={'source_topic_id': first['topic_id'], 'source_id': 'only-first'}).status_code == 400
        assert client.get(base + '/assets/only-first', params=second).status_code == 404
        assert client.post(base + '/workspaces', json={'action': 'pause', 'kind': 'businesses', 'id': second['business_id']}).status_code == 200
        rows = {row['id']: row for row in client.get(base + '/workspaces/summary').json()['items']}
        assert rows[second['topic_id']]['business_paused'] and rows[first['topic_id']]['business_paused']
        archived = client.post(base + '/workspaces', json={'action': 'archive', 'kind': 'topics', 'id': first['topic_id']})
        assert archived.status_code == 200, archived.text
        assert client.get(base + '/sources', params=first).status_code == 200
        assert client.put(base + '/policy', params=first, json={'version': 0, 'policy': {}}).status_code == 409


def test_phone_export_reads_authorized_original_only_inside_its_business(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    digest = hashlib.sha256(base64.b64decode(image)).hexdigest()
    base = "/api/plugins/operations"
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def create(name):
            folder = tmp_path.parent / (tmp_path.name + name)
            body = {"action": "create", "name": name, "folder": str(folder), "request_id": str(uuid.uuid4())}
            return client.post(base + "/workspaces", json=body).json()

        owner, other = create("甲"), create("乙")
        original = {"name": "海边.png", "data": image}
        uploaded = client.post(base + "/assets", params=owner, json={**original, "authorized": True})
        assert uploaded.json() == {"id": digest}

        def records(scope):
            params = dict(scope, record=digest)
            return client.get(base + "/library/assets", params=params).json()["asset"]

        url = base + "/assets/" + digest
        entry, = records(owner)
        assert entry["id"] == entry["sha256"] == digest
        assert entry["authorized"] is True and not entry.get("revoked")
        assert all(entry[key] == owner[key] for key in ("business_id", "topic_id"))
        assert client.get(url, params=owner).json() == original
        assert not records(other)
        assert client.get(url, params=other).status_code == 404
        assert client.post(url + "/revoke", params=owner).status_code == 200
        assert not records(owner)
        assert client.get(url, params=owner).status_code == 404


def test_outdated_directory_requires_explicit_development_reset(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    (tmp_path / 'config.yaml').write_text('{}')
    from plugins.operations.workspaces import Workspaces
    directory = Workspaces()
    with directory.connection() as db:
        db.execute('PRAGMA user_version=0')
    from hermes_cli import web_server
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        response = client.get('/api/plugins/operations/workspaces')
        assert response.status_code == 409
        assert '清理运营数据' in response.json()['detail']

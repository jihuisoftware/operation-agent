"""Full private-HTTP workflow with real storage/claims and simulated providers/Desktop receipts."""
import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest
from starlette.testclient import TestClient

from devtools import operations_debug as debug
from plugins.operations.policy import DEFAULT
from tests.plugins.operations_support import organized_response, passing_cover_review
from tests.waiting import wait_until


def cover_response(parts):
    assert parts[0]['type'] == 'text'
    assert all(part['image_url']['url'].startswith('data:image/') for part in parts[1:])
    if len(parts) == 3:
        return passing_cover_review()
    assert len(parts) == 2
    return dict(purpose='daily', cover_choice='design_new', template='xiaohongshu',
                palette='blue', reason='原图没有路线信息，需要在封面标明主题')


def model(**kwargs):
    content = kwargs['messages'][1]['content']
    data = content if isinstance(content, list) else json.loads(content)
    if isinstance(data, list):
        assert kwargs['task'] == 'vision'
        result = cover_response(data)
    elif 'allowed' in data and 'message' in data:
        result = {'actions': [], 'reason': '等待运营人员决定', 'reply': ''}
    elif data.get('task') == 'industry_analysis':
        from tests.plugins.operations_support import industry_response as finding
        result = finding(data)
    elif data.get('task') == 'organize_sources':
        result = organized_response(data)
    elif 'candidates' in data:
        result = {'actions': [{'id': data['candidates'][0]['id'], 'text': '开放时间为九点。', 'knowledge_ids': [0]}]}
    elif 'content' in data:
        result = {'pass': True, 'reason': '来源与授权图片一致'}
    elif 'assets' in data:
        result = {'title': '步行路线', 'body': '开放时间为九点。', 'asset_ids': [data['assets'][0]['id']],
                  'source_ids': [data['sources'][0]['id']]}
    else:
        result = {'topics': [{'title': '步行路线', 'reason': '有可追溯资料', 'source_ids': [data['sources'][0]['id']]}]}
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))], usage=None)


def providers(monkeypatch):
    from tools import web_tools
    from agent import auxiliary_client
    monkeypatch.setattr(web_tools, 'web_search_tool', lambda *a, **k: '{"data":{"web":[]}}')
    async def extract(*args, **kwargs):
        return json.dumps({'results': [{'title': '步行开放资料', 'content': '步行路线开放时间为九点。', 'author': '模拟资料作者'}]})
    monkeypatch.setattr(web_tools, 'web_extract_tool', extract)
    monkeypatch.setattr(auxiliary_client, 'call_llm', model)
    from tests.plugins.operations_support import mock_writer_transport
    mock_writer_transport(monkeypatch, model)


@pytest.mark.parametrize('mode', ('normal', 'quick'))
def test_blueprint_to_report_through_authenticated_profile_http(tmp_path, monkeypatch, record_property, mode):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    dev = tmp_path / 'profiles' / 'acceptance'
    dev.mkdir(parents=True)
    for home in (tmp_path, dev):
        (home / 'config.yaml').write_text('development:\n  operations_debug: true\n')
    providers(monkeypatch)
    from plugins.operations.content_release import fingerprint
    from hermes_cli import web_server
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        trace = []
        def request(method, path, body=None):
            response = client.request(method, '/api/plugins/operations' + path, params={'profile': 'acceptance'}, json=body)
            assert response.status_code == 200, response.text
            result = response.json() if 'application/json' in response.headers.get('content-type', '') else response.text
            if path != '/worker/poll' or result.get('command'):
                trace.append({'method': method, 'path': path, 'result': result})
            return result
        policy = deepcopy(DEFAULT)
        policy.update(enabled=True, image_mode='basic',topic='步行', goal='整理路线信息并运营测试号', account_id='me',
                      sources=['https://example.org/walk'], knowledge=['开放时间为九点。'], follow_terms=['步行'])
        policy['modules'] = {key: True for key in policy['modules']}
        policy['allowed'] = {key: mode == 'normal' for key in policy['allowed']}
        catalog = request('GET', '/blueprints')
        cover = BytesIO()
        Image.new('RGB', (32, 32), 'white').save(cover, format='PNG')
        asset = request('POST', '/assets', {'name': '原创测试封面.png', 'data': base64.b64encode(cover.getvalue()).decode(), 'authorized': True})
        applied = request('POST', '/blueprints/apply', {
            'version': catalog['version'], 'policy': policy, 'request_id': 'apply-acceptance', 'mode': 'enable'})
        version = applied['version']
        request('POST', '/worker/poll', {'worker': 'simulated-desktop', 'busy': True})
        request('POST', '/platforms/observe', dict(worker='simulated-desktop', platform='xiaohongshu',
                                                  state='logged_in', account_id='me'))
        body = {'task': 'pipeline', 'tasks': list(debug.TASKS), 'version': version, 'request_id': 'http-acceptance', 'mode': mode,
                **({'external_actions': 'execute_once'} if mode == 'quick' else {})}
        commands = []
        live_seen = set()
        def pump():
            response = request('POST', '/worker/poll', {'worker': 'simulated-desktop'})
            command = response['command']
            if command:
                commands.append(command)
                payload = command["payload"]
                if command["kind"] == "account":
                    answer = {"state": "logged_in", "account_id": "me"}
                elif command["kind"] == "inbox" and payload.get("read_comment"):
                    answer = {"account_id": "me", "target": "comment:1", "ready": True, "body": "步行路线几点开放？"}
                elif command["kind"] == "inbox":
                    answer = {"account_id":"me","notification_source":payload.get("notification_source"),
                              "items":[{"id":payload["kind"]+":1","text":"步行，开放时间？","follows_me":True}]}
                else:
                    answer = {"state":"published" if command["kind"]=="publish" else "confirmed",
                              "evidence":"模拟桌面核对成功","url":"https://example.org/result"}
                try:
                    live = request("GET", "/debug/debug:http-acceptance")
                    live_seen.update(step["id"] for step in live["run"]["steps"] if step["state"]=="running")
                finally:
                    # Always release the worker before checking the simulated transcript.
                    request("POST", "/worker/ack", {"id":command["id"],"worker":"simulated-desktop","result":answer})
            return pending.done()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(request, 'POST', '/debug/run', body)
            wait_until(pump, timeout=60, interval=0.02, what='完整运营 HTTP 链路完成')
            result = pending.result(timeout=5)
        detail = request('GET', '/debug/' + result['id'])
        report = request('GET', '/reports/' + result['day'])
        record_property('acceptance', json.dumps({'mode': 'simulated', 'detail': detail, 'http_trace': trace, 'report': report}, ensure_ascii=False))
        assert result['state']=='needs_attention',result['detail']
        assert not any(step['state']=='failed' for step in result['steps']),result['steps']
        assert next(step for step in result['steps'] if step['id']=='publish')['state']=='skipped'
        assert result['external_actions']=={'total':1,'confirmed':1}
        assert request('GET','/policy')['policy']['allowed']==policy['allowed']
        assert 'comment' in live_seen
        reads = [c for c in commands if c["kind"] == "inbox" and c["payload"].get("read_comment")]
        assert [c["payload"]["target"] for c in reads] == ["comment:1"]
        assert commands.index(reads[0]) < next(i for i,c in enumerate(commands) if c["kind"] == "interact")
        (comment,) = request("GET", "/debug/" + result["id"] + "/tasks/comment")["actions"]
        (stored,) = request("GET", "/library/interactions")["actions"]
        assert comment["id"] == stored["id"] and comment["action_revision"] == stored["action_revision"]
        assert not any(c['kind'] in ('publish','message_review') for c in commands)
        assert len(request('GET', '/sources')['items']) == 1
        assert request('GET', '/organized-sources')['usable'] == 1
        assert '已核对成功 1 次' in report
        draft=next(item for item in request('GET','/state')['content'] if item['id']==result['content_id'])
        assert draft['cover_origin'] == 'designer' and draft['asset_ids'][0] != asset['id']
        path='/content/'+draft['id']
        release=request('POST',path+'/approve',{'content_revision':fingerprint(draft),'expected_revision':0,'version':version})
        assert release['reviewer']=='human'
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(request,'POST',path+'/publish-now',{'expected_revision':release['revision'],'content_revision':release['content_revision']})
            wait_until(pump,timeout=60,interval=0.02,what='审核后的模拟发布回执')
            assert pending.result(timeout=5)['state']=='published'
        assert sum(c['kind']=='publish' for c in commands)==1
        published = next(command for command in commands if command['kind'] == 'publish')
        for command in commands:
            payload=command["payload"]
            assert payload["policy_version"]==version
            assert payload.get("kind")!="dm"
            if command["kind"]!="account":
                assert payload["account_id"]=="me"
        import hashlib
        images = published["payload"]["content"]["asset_ids"]
        assert images == draft["asset_ids"]
        assert images.count(asset["id"]) == 1
        assert fingerprint(published["payload"]["content"]) == release["content_revision"]
        for image_id in images:
            picture = request("GET","/assets/"+image_id)
            raw = base64.b64decode(picture["data"])
            assert hashlib.sha256(raw).hexdigest() == image_id
            if image_id == asset["id"]:
                assert raw == cover.getvalue()
        assert published['payload']['content']['id'] == result['content_id']
        assert published['payload']['content']['organization_ids']
        assert request('POST', '/debug/run', body) == result
        assert request('POST', '/worker/poll', {'worker': 'simulated-desktop'})['command'] is None
        assert client.get('/api/plugins/operations/debug/' + result['id']).status_code == 404
        assert client.get('/api/plugins/operations/state').json()['policy']['topic'] == ''

"""A publish decision belongs to one running worker and the saved plan version."""
import base64
from io import BytesIO
import json
import time

import pytest
from PIL import Image

from plugins.operations import model
from plugins.operations.policy import validate_policy
from plugins.operations.publish_decision import choose
from plugins.operations.store import Store


@pytest.mark.parametrize("method", ["computer_use", "hybrid"])
def test_saved_publish_method_controls_worker_decision(tmp_path, monkeypatch, method):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store(tmp_path / 'topic.db')
    version, policy = store.policy()
    assert validate_policy({})['publish_method'] == 'normal'
    with pytest.raises(ValueError, match='网页操作方式'):
        validate_policy({'publish_method': 'other'})
    policy.update(publish_method=method, web_visual_fallback=True, enabled=True, topic='话题', goal='目标')
    policy['modules']['publish'] = True
    version = store.configure(policy, version)
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('c', NULL, 'publish', ?, 'running', 'owner', ?, '{}')",
                   (json.dumps({'policy_version': version, 'content': {'asset_ids': ['image'], 'body': ''}}), time.time() + 60))
    calls = []
    response = {'action': 'click', 'x': 401, 'y': 100}
    def generate(store, policy, day, instruction, data, **kwargs):
        calls.append(kwargs['image_parts'])
        return response
    monkeypatch.setattr(model, 'generate', generate)
    buf = BytesIO()
    Image.new('RGB', (100, 80)).save(buf, 'PNG')
    image = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
    body = {'command_id': 'c', 'worker': 'owner', 'screenshot': image, 'turn': 1}
    with pytest.raises(ValueError, match='当前执行窗口'):
        choose(store, {**body, 'worker': 'other'})
    with pytest.raises(ValueError):
        choose(store, {**body, 'screenshot': 'broken'})
    assert choose(store, body) == response
    assert calls == [[{'type': 'image_url', 'image_url': {'url': image}}]]
    with pytest.raises(ValueError, match='已请求过'):
        choose(store, body)
    response['x'] = 1000
    with pytest.raises(ValueError, match='坐标'):
        choose(store, {**body, 'turn': 2})
    if method == 'hybrid':
        version = store.configure({**policy, 'web_visual_fallback': False}, version)
        with store.connection() as db:
            db.execute("UPDATE commands SET payload=json_set(payload,'$.policy_version',?) WHERE id='c'", (version,))
        with pytest.raises(ValueError, match='规则已变更'):
            choose(store, {**body, 'turn': 3})
    store.configure({**policy, 'publish_method': 'normal'}, version)
    with pytest.raises(ValueError, match='规则已变更'):
        choose(store, {**body, 'turn': 2})
    assert len(calls) == 2

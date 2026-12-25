"""Web operation policy, learning and recovery use the owning topic."""
import pytest

from plugins.operations.policy import validate_policy
from plugins.operations.store import Store


def test_hybrid_topic_roundtrip_and_legacy(tmp_path):
    store = Store(tmp_path / 'topic.db')
    version, rules = store.policy()
    assert rules['publish_method'] == 'normal'
    version = store.configure({**rules, 'publish_method': 'hybrid'}, version)
    assert Store(tmp_path / 'topic.db').policy()[1]['publish_method'] == 'hybrid'
    store.configure({**rules, 'publish_method': 'normal'}, version)
    assert store.policy()[1]['publish_method'] == 'normal'
    assert validate_policy({'publish_method': 'computer_use'})['publish_method'] == 'computer_use'
    with pytest.raises(ValueError):
        validate_policy({'publish_method': 'script'})


def test_learning_requires_live_command_and_verified_receipt(tmp_path, monkeypatch):
    import json
    import time
    from plugins.operations import model, web_automation as web
    store = Store(tmp_path / 'topic.db')
    version, rules = store.policy()
    rules.update(publish_method='hybrid', enabled=True, topic='话题', goal='目标',
                 notification_platforms=['weibo'])
    rules['modules']['dm'] = True
    version = store.configure(rules, version)
    payload = {'policy_version': version, 'readonly_inventory': 'weibo_notifications',
               'notification_sources': ['reply']}
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('c', NULL, 'account', ?, 'running', 'owner', ?, '{}')",
                   (json.dumps(payload), time.time() + 120))
    body = dict(worker='owner', command_id='c', version=version, site='weibo', task='reply',
                key='a'*64, ask=True, choices=[{'role': 'tab', 'name': '评论提醒', 'key': 'b'*64}])
    calls = []
    def generate(*args, **kwargs):
        calls.append(args[-1])
        return {'index': 0}
    monkeypatch.setattr(model, 'generate', generate)
    for change in [{'worker':'other'}, {'version': -1}, {'task':'editor'}, {'site':'zhihu'},
                   {'choices':[dict(body['choices'][0], name='短信验证码')]}]:
        with pytest.raises(ValueError):
            web.resolve(store, {**body, **change})
    assert not calls
    first = web.resolve(store, body)
    assert first['method'] == 'model'
    assert not web.report(store)
    with pytest.raises(ValueError):
        web.resolve(store, body)
    proof = {**body, 'ticket':first['ticket'], 'ok':True}
    web.observe(store, proof)
    with pytest.raises(ValueError):
        web.observe(store, proof)
    restored = Store(tmp_path / 'topic.db')
    warm = web.resolve(restored, body)
    assert warm['method'] == 'memory'
    assert len(calls) == 1
    assert not web.report(Store(tmp_path / 'another.db'))
    web.observe(store, dict(body, ticket=warm['ticket'], ok=False))
    assert web.report(store)[0]['paused']
    changed = web.resolve(store, dict(body, local=0, choices=[dict(body['choices'][0], key='c'*64)]))
    web.observe(store, dict(body, ticket=changed['ticket'], ok=True))
    rule = web.report(store)[0]
    assert '评论提醒' not in str(rule) and rule['rollback']
    web.manage(store, dict(rule, action='rollback'))
    assert web.resolve(store, body)['method'] == 'memory'
    web.manage(store, dict(web.report(store)[0], action='remove'))
    assert not web.report(store)
    store.configure(dict(rules, publish_method='normal'), version)
    with pytest.raises(ValueError):
        web.resolve(store, body)


def test_manual_assistant_rechecks_window_and_uses_only_proven_plans(tmp_path, monkeypatch):
    from plugins.operations import model, readiness, web_automation as web
    from plugins.operations.workspaces import Workspaces
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    version, rules = store.policy()
    rules.update(publish_method='hybrid', topic='账号检查', goal='网页助手')
    version = store.configure(rules, version)
    body = dict(site='weibo', version=version, worker='owner', goal='活动在哪儿', key='a'*64)
    with pytest.raises(ValueError, match='接管'):
        web.manual_context(store, body)
    readiness.takeover(store, 'owner', True)
    body.update(web.manual_context(store, body))
    calls = []
    def generate(*args, **kwargs):
        calls.append(args[-1])
        return {'steps':['找到活动中心']}
    monkeypatch.setattr(model, 'generate', generate)
    with pytest.raises(ValueError):
        web.plan(store, {**body, 'goal': '验证码是多少'})
    plan = web.plan(store, body)
    assert plan['source'] == 'model'
    web.remember_plan(store, {**body, 'ok': True, 'steps':plan['steps']})
    assert web.plan(store, body)['source'] == 'memory'
    assert len(calls) == 1
    with pytest.raises(ValueError, match='没有允许导航'):
        web.remember_plan(store, {**body, 'ok': True, 'steps': ['进入活动中心']})
    with store.connection() as db:
        db.execute("""UPDATE objects SET data='["进入活动中心"]' WHERE kind='web_plan'""")
    with pytest.raises(ValueError, match='没有允许导航'):
        web.plan(store, body)
    assert len(calls) == 1
    readiness.takeover(store, 'owner', False)
    with pytest.raises(ValueError):
        web.plan(store, body)


def test_hybrid_mode_is_selected_when_claimed_not_trusted_from_request(tmp_path):
    from plugins.operations.store import encoded
    import time
    store = Store(tmp_path / 'topic.db')
    version, rules = store.policy()
    rules.update(enabled=True, topic='运营', goal='检查', publish_method='hybrid')
    rules['modules']['research'] = True
    version = store.configure(rules, version)
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('read', NULL, 'account', ?, 'queued', NULL, ?, '{}')",
                   (encoded({'policy_version': version}), time.time()+60))
    assert store.claim('old') is None
    assert store.claim('invalid', web_protocol=True) is None
    command = store.claim('worker', web_protocol=1)
    assert command['web_method'] == 'hybrid'
    assert command['intent'] == 'account.check'


def test_web_activity_counts_web_model_only_and_redacts_receipts(tmp_path):
    from plugins.operations import web_activity
    from plugins.operations.store import encoded
    store = Store(tmp_path / 'topic.db')
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('q',NULL,'account',?,'done','w',1,?)",
                   (encoded({'private': '不要记录'}), encoded({'text':'不要记录','state':'confirmed'})))
        web_activity.start(db, {'id':'q','payload':{},'intent':'account.check'}, 'hybrid')
        web_activity.recovery(db,'q','model','verified')
        web_activity.finish(db,'q')
        web_activity.record_budget(db, 'first', {'command':'q', 'purpose':'structure'})
        db.execute("INSERT INTO model_budget_usage VALUES ('first','','d','d','confirmed',55,0)")
        db.execute("INSERT INTO model_budget_usage VALUES ('other','','d','d','confirmed',88,0)")
    report = web_activity.recent(store)
    assert report['calls'] == 1 and report['tokens'] == 55
    assert report['runs'][0]['state'] == 'confirmed'
    assert report['runs'][0]['recovery'] == {'method': 'model', 'outcome': 'verified'}
    assert '不要记录' not in str(report)


def test_empty_login_candidates_allow_structure_then_opted_in_vision(tmp_path, monkeypatch):
    import base64
    from io import BytesIO
    from PIL import Image
    from plugins.operations import model, readiness, web_automation as web
    from plugins.operations.workspaces import Workspaces

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Workspaces().store()
    version, policy = store.policy()
    version = store.configure(dict(policy, publish_method='hybrid'), version)
    readiness.takeover(store, 'desk', True)
    body = dict(site='weibo', task='login', worker='desk', version=version, key='c'*64, request='one',
                ask=True, choices=[], local=-1, summary={'ax': 3, 'text': '不可外发内容'})
    calls = []

    def generate(*args, **kwargs):
        assert '不可外发内容' not in str(args[-1])
        calls.append(bool(kwargs.get('image_parts')))
        return {'index': -1, 'point': [300, 400]}

    monkeypatch.setattr(model, 'generate', generate)
    text = web.resolve(store, body)
    assert text['method'] == 'model' and 'point' not in text
    buf = BytesIO()
    Image.new('RGB', (100, 80)).save(buf, 'PNG')
    screenshot = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
    with pytest.raises(ValueError, match='截图许可'):
        web.resolve(store, dict(body, screenshot=screenshot, request='unauthorized'))
    vision = web.resolve(store, dict(body, screenshot=screenshot, visual_consent=True))
    assert vision == {'method': 'vision', 'index': -1, 'point': [300, 400], 'next': 'none'}
    assert calls == [False, True]
    assert web.report(store) == []
    with pytest.raises(ValueError, match='已分析'):
        web.resolve(store, dict(body, screenshot=screenshot, visual_consent=True))
    assert calls == [False, True]


def test_login_plan_never_escalates_a_status_check():
    from plugins.operations.web_automation import _checked_steps
    assert _checked_steps(['打开登录页'], '帮我跳转到登录页面') == ['打开登录页']
    for goal in ('只检查登录', '不要打开登录页面', '找到登录入口'):
        with pytest.raises(ValueError):
            _checked_steps(['打开登录页'], goal)
    with pytest.raises(ValueError):
        _checked_steps(['打开登录页', '进入活动中心'], '打开登录页')


def test_command_vision_consent_is_distinct_from_publish_and_manual(tmp_path, monkeypatch):
    import base64
    import json
    import time
    from io import BytesIO
    from PIL import Image
    from plugins.operations import model, web_automation as web

    store = Store(tmp_path / 'topic.db')
    version, rules = store.policy()
    rules.update(publish_method="hybrid", web_visual_fallback=True, enabled=True, topic="收件", goal="通知")
    rules["modules"]["dm"] = True
    stream = BytesIO()
    Image.new("RGB", (80, 100)).save(stream, "PNG")
    shot = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
    calls = []

    def choose(*args, **kwargs):
        calls.append(bool(kwargs.get("image_parts")))
        return {"index": 0}

    monkeypatch.setattr(model, "generate", choose)
    for allow in (False, True):
        version = store.configure(dict(rules, web_visual_controls=allow), version)
        payload = {"policy_version": version, "readonly_inventory": "weibo_notifications",
                   "notification_sources": ["reply"]}
        with store.connection() as db:
            db.execute("INSERT OR REPLACE INTO commands VALUES ('q',NULL,'account',?,'running','desk',?,'{}')",
                       (json.dumps(payload), time.time()+90))
        body = dict(worker="desk", command_id="q", site="weibo", task="reply", version=version,
                    choices=[dict(name="评论提醒", role="tab", key="e"*64)], key="d"*64,
                    screenshot=shot, ask=True, visual_consent=True)
        if not allow:
            with pytest.raises(ValueError, match="未授权后台"):
                web.resolve(store, body)
            assert not calls
        else:
            body["key"] = "a"*64
            assert web.resolve(store, body)["method"] == "vision"
            assert calls == [True]


@pytest.mark.parametrize("kind,payload", [
    ("account", {}), ("account", {"wake_probe": True}),
    ("account", {"readonly_inventory": "xiaohongshu_collection"}),
    ("account", {"readonly_inventory": "xiaohongshu_metrics"}),
    ("account", {"readonly_inventory": "comment"}),
    ("inbox", {"kind": "reply"}), ("inbox", {"kind": "dm", "operator_dm": "receive"}),
    ("publish", {}), ("verify", {"kind": "publish"}),
    ("interact", {"kind": "comment"}), ("interact", {"kind": "follow"}),
    ("interact", {"kind": "reply"}),
    ("interact", {"kind": "dm", "operator_dm": "approved", "item": {"thread_id": "one"}}),
    ("message_review", {"source": "reply", "verify_only": False}),
    ("message_review", {"source": "follow", "verify_only": True}),
])
def test_each_web_intent_can_recover_only_by_observing(tmp_path, monkeypatch, kind, payload):
    import json
    import time
    from plugins.operations import model, web_automation as web
    store = Store(tmp_path / 'topic.db')
    version, policy = store.policy()
    policy['modules']['research'] = True
    version = store.configure(dict(policy, publish_method='hybrid', enabled=True, topic='测试', goal='观察'), version)
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('c', NULL, ?, ?, 'running', 'w', ?, '{}')",
                   (kind, json.dumps(dict(payload, policy_version=version)), time.time() + 120))
    option = dict(role="button", name="等待页面加载", key="b"*64)
    request = dict(worker='w', command_id='c', version=version, site='xiaohongshu', task='recovery',
                   goal="不可信的内容", key='a'*64, ask=True, choices=[option])
    calls = []

    def choose(*args, **kwargs):
        calls.append(args[-1])
        return {"index": -1, "next": "wait"}

    monkeypatch.setattr(model, "generate", choose)
    for wrong in [dict(worker='other'), dict(site='zhihu'), dict(choices=[dict(option, name="发送")]),
                  dict(screenshot="bad", visual_consent=True), dict(local=0)]:
        with pytest.raises(ValueError):
            web.resolve(store, {**request, **wrong})
    assert not calls
    picked = web.resolve(store, request)
    assert picked["index"] == 0 and "不可信" not in str(calls) and not web.report(store)
    web.observe(store, dict(request, ticket=picked["ticket"], ok=True))
    assert web.resolve(store, request)["method"] == "memory"
    assert len(calls) == 1

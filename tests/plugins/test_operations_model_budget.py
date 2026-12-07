"""Editable model budgets persist usage, serialize token calls and exempt development debugging."""
from copy import deepcopy
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from plugins.operations import model
from plugins.operations.model_budget_settings import read, save
from plugins.operations.policy import DEFAULT, local_day, validate_policy
from plugins.operations.store import Store
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    directory = Workspaces()
    store = directory.store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic='运营预算', goal='验证预算')
    policy['modules']['content'] = True
    store.configure(policy, 0)
    monkeypatch.setattr('agent.auxiliary_client.call_llm', lambda **kwargs: response(6))
    return store


def response(tokens=None):
    return SimpleNamespace(usage=None if tokens is None else {'total_tokens': tokens},
                          choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))])


def configure(store, **changes):
    version, policy = store.policy()
    policy.update(changes)
    store.configure(policy, version)
    return store.policy()[1]


def generate(store):
    policy = store.policy()[1]
    return model.generate(store, policy, local_day(policy), '测试模型预算', {})


def test_new_defaults_and_existing_limits_roundtrip(configured):
    from plugins.operations.daily_tasks import usage
    assert usage(configured, local_day(configured.policy()[1]), configured.policy()[1])['unit'] == 'Token'
    assert configured.policy()[1]['model_budget_mode'] == 'tokens'
    assert configured.policy()[1]['model_tokens'] == 1_000_000
    configure(configured, model_calls=17)
    assert Store(configured.path).policy()[1]['model_calls'] == 17
    with pytest.raises(ValueError, match='tokens'):
        validate_policy({**configured.policy()[1], 'model_tokens': -1})
    with pytest.raises(ValueError, match='预算方式'):
        validate_policy({**configured.policy()[1], 'model_budget_mode': 'unknown'})


def test_old_disabled_call_budget_reads_as_zero_tokens(configured):
    import json
    with configured.connection() as db:
        old = json.loads(db.execute('SELECT data FROM settings WHERE id=1').fetchone()[0])
        old.update(model_calls=0, model_budget_mode='calls')
        db.execute('UPDATE settings SET data=? WHERE id=1', (json.dumps(old),))
    assert configured.policy()[1]['model_tokens'] == 0
    with pytest.raises(ValueError, match='当前主题每日 Token'):
        generate(configured)


def test_legacy_count_limits_use_saved_token_allowance_at_both_scopes(configured):
    with configured.connection() as db:
        db.execute("""UPDATE settings SET data=json_set(data, '$.model_budget_mode','calls',
                   '$.model_calls',1,'$.model_tokens',40) WHERE id=1""")
        db.execute("""UPDATE directory.preferences SET data=json_set(data, '$.model_budget_mode','calls',
                   '$.model',1,'$.model_tokens',12) WHERE id='limits'""")
    generate(configured)
    generate(configured)
    with pytest.raises(ValueError, match='全部主题共享每日 Token'):
        generate(configured)
    assert read(configured)['usage']['calls'] == 2


def test_unlimited_topic_respects_shared_limit_and_keeps_usage(configured):
    current = read(configured)
    save(configured, {'version': current['version'], 'config': {**current['config'], 'tokens': 10}})
    configure(configured, model_tokens=None, model_calls=0)
    generate(configured)
    generate(configured)
    with pytest.raises(ValueError, match='全部主题共享每日 Token'):
        generate(configured)
    current = read(configured)
    save(configured, {'version': current['version'], 'config': {**current['config'], 'tokens': None}})
    generate(configured)
    assert read(configured)['usage']['tokens'] == 18
    configure(configured, model_tokens=10)
    with pytest.raises(ValueError, match='当前主题每日 Token'):
        generate(configured)


def test_unknown_usage_is_not_free_and_debug_remains_exempt(configured, monkeypatch):
    from devtools.operations_debug import DebugStore
    configure(configured, model_budget_mode='tokens', model_tokens=100)
    monkeypatch.setattr('agent.auxiliary_client.call_llm', lambda **kwargs: response())
    generate(configured)
    with pytest.raises(ValueError, match='未确认'):
        generate(configured)
    debug = DebugStore('debug:token-test')
    assert generate(debug) == {}
    assert read(configured)['usage']['unknown'] == 1
    configure(configured, model_tokens=None)
    generate(configured)
    assert read(configured)['usage']['unknown'] == 2


def test_shared_budget_cannot_be_reset_by_saving_one_topic(configured):
    current = read(configured)
    saved = save(configured, {'version': current['version'], 'config': {'mode': 'tokens', 'calls': 200, 'tokens': 10}})
    with pytest.raises(ValueError, match='已变更'):
        save(configured, {'version': current['version'], 'config': saved['config']})
    configure(configured, model_calls=300)
    assert read(configured)['config'] == saved['config']
    directory = configured.workspace
    other = directory.create('另一个主题', business=configured.scope['business_id'])
    sibling = directory.store(other['business_id'], other['topic_id'])
    configure(sibling, enabled=True, goal='其他主题', modules=configured.policy()[1]['modules'])
    generate(configured)
    generate(sibling)
    with pytest.raises(ValueError, match='全部主题共享每日 Token'):
        generate(configured)
    assert read(configured)['usage']['tokens'] == 12


def test_inflight_token_call_blocks_another_topic_until_receipt(configured, monkeypatch):
    current = read(configured)
    save(configured, {'version': current['version'], 'config': {'mode': 'tokens', 'calls': 200, 'tokens': 100}})
    directory = configured.workspace
    scope = directory.create('并发主题', business=configured.scope['business_id'])
    other = directory.store(scope['business_id'], scope['topic_id'])
    configure(other, enabled=True, goal='验证共享预算', modules=configured.policy()[1]['modules'])
    entered, release = Event(), Event()

    def provider(**kwargs):
        entered.set()
        assert release.wait(10)
        return response(6)

    monkeypatch.setattr('agent.auxiliary_client.call_llm', provider)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(generate, configured)
        try:
            assert entered.wait(10)
            with pytest.raises(ValueError, match='尚未返回'):
                generate(other)
        finally:
            release.set()
        assert pending.result(timeout=10) == {}
    monkeypatch.setattr('agent.auxiliary_client.call_llm', lambda **kwargs: response(6))
    assert generate(other) == {}


def test_existing_usage_is_imported_before_enabling_token_budget(configured):
    day = local_day(configured.policy()[1])
    configured.event('model_call', {'day': day, 'run_id': 'legacy'})
    configured.event('usage', {'day': day, 'run_id': 'legacy', 'tokens': {'prompt_tokens': 8, 'completion_tokens': 4}})
    with configured.connection() as db:
        db.execute('DELETE FROM directory.model_budget_imports')
    reopened = configured.workspace.store(configured.scope['business_id'], configured.scope['id'])
    configure(reopened, model_budget_mode='tokens', model_tokens=10)
    with pytest.raises(ValueError, match='Token 预算'):
        generate(reopened)
    assert read(reopened)['usage']['tokens'] == 12
    reopened_again = configured.workspace.store(configured.scope['business_id'], configured.scope['id'])
    assert read(reopened_again)['usage']['tokens'] == 12


def test_token_budget_counts_all_normalized_provider_attempts(configured, monkeypatch):
    from agent import token_ledger
    configure(configured, model_budget_mode='tokens', model_tokens=10)
    version, policy = configured.policy()
    configured.start_run(local_day(policy), 'content', 'provider-attempts', version)

    def provider(**kwargs):
        for _ in range(2):
            token_ledger.Attempt().finish(normalized={'total_tokens': 6, 'prompt_tokens': 4, 'output_tokens': 2})
        return response(6)

    monkeypatch.setattr('agent.auxiliary_client.call_llm', provider)
    generate(configured)
    assert read(configured)['usage']['tokens'] == 12
    with pytest.raises(ValueError, match='Token 预算'):
        generate(configured)


def test_topic_budget_save_is_independent_of_queued_work_and_stale_plans(configured):
    from plugins.operations.daily_tasks import usage
    from plugins.operations.model_budget_settings import read_topic, save_topic
    version, policy = configured.policy()
    day = local_day(policy)
    generate(configured)
    with configured.connection() as db:
        db.execute("INSERT INTO actions(id,day,version,kind,target,state,data,result,created) VALUES ('waiting',?,1,'publish','post','queued','{}','{}','now')", (day,))
        db.execute("INSERT INTO commands(id,action_id,kind,payload,state,worker,expires,result) VALUES ('web','waiting','publish','{}','queued',NULL,0,'{}')")
    before = read_topic(configured)
    body = {'version': before['version'], 'config': {'tokens': 6}}
    saved = save_topic(configured, body)
    assert saved['config']['tokens'] == read(configured)['config']['tokens'] == 6
    assert configured.policy() == (version, policy)
    assert usage(configured, day, policy)['model_limit'] == 6
    with configured.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id='waiting'").fetchone()[0] == 'queued'
        assert db.execute("SELECT state FROM commands WHERE id='web'").fetchone()[0] == 'queued'
    with pytest.raises(ValueError, match='已变更'):
        save_topic(configured, body)
    with pytest.raises(ValueError, match='当前主题每日 Token'):
        generate(configured)
    configured.configure({**policy, 'model_tokens': 100}, version)
    assert read_topic(configured)['config']['tokens'] == read(configured)['config']['tokens'] == 6
    assert read(configured)['usage']['tokens'] == 6


def test_topic_overrides_are_checked_per_call_under_an_explicit_shared_limit(configured):
    from plugins.operations.model_budget_settings import read_topic, save_topic
    sibling_scope = configured.workspace.create('另一个业务')
    sibling = configured.workspace.store(sibling_scope['business_id'], sibling_scope['topic_id'])
    configure(sibling, enabled=True, goal='其他主题', modules=configured.policy()[1]['modules'])
    shared = read(configured)
    save(configured, {'version': shared['version'], 'config': {'tokens': 6}})
    save_topic(configured, {'version': read_topic(configured)['version'], 'config': {'tokens': 0}})
    save_topic(sibling, {'version': read_topic(sibling)['version'], 'config': {'tokens': None}})
    with pytest.raises(ValueError, match='当前主题每日 Token'):
        generate(configured)
    generate(sibling)
    with pytest.raises(ValueError, match='全部主题共享每日 Token'):
        generate(sibling)


@pytest.mark.parametrize('phase', ['design', 'review'])
def test_cover_budget_uses_call_receipt_even_when_plugin_fails(configured, monkeypatch, phase):
    from agent import token_ledger
    from agent.token_tracking import run_tracked_turn
    from plugins.operations import designer_workflow

    def exchange(spec, image):
        def call(_agent):
            purpose = 'chat' if phase == 'design' else 'vision'
            attempt = token_ledger.Attempt(model='test', provider='openai', purpose=purpose)
            attempt.finish(response={'usage': {'prompt_tokens': 4000, 'completion_tokens': 69}})
            return {'final_response': '{}'}

        if phase == 'design':
            run_tracked_turn(call, SimpleNamespace(session_id='cover-agent'))
        else:
            call(None)
        raise ValueError('封面结果格式无效')

    monkeypatch.setattr(designer_workflow.engine, 'exchange', exchange)
    with pytest.raises(ValueError, match='封面结果格式无效'):
        designer_workflow.model_step(configured, {'automatic': True}, phase, {})
    usage = read(configured)['usage']
    assert (usage['tokens'], usage['unknown'], usage['pending']) == (4069, 0, 0)
    assert generate(configured) == {}


@pytest.mark.parametrize('usage, expected', [({'total_tokens': 17}, (17, 0)), ({}, (0, 1))])
def test_cover_budget_without_runtime_receipt(configured, monkeypatch, usage, expected):
    from contextlib import nullcontext
    from plugins.operations import designer_workflow

    result = {'usage': usage}
    monkeypatch.setattr(designer_workflow.engine, 'exchange', lambda *_: nullcontext((None, result)))
    assert designer_workflow.model_step(configured, {'automatic': False}, 'design', {}) == result
    saved = read(configured)['usage']
    assert (saved['tokens'], saved['unknown']) == expected

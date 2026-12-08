"""Editable topic and Profile model budgets; saved lower limits stay authoritative."""
import json

DEFAULT_CALLS = 200
DEFAULT_TOPIC_TOKENS = 10_000_000
DEFAULT_PROFILE_TOKENS = 20_000_000
LEGACY_TOKENS = 1_000_000
POLICY_DEFAULTS = {'model_budget_mode': 'tokens', 'model_tokens': DEFAULT_TOPIC_TOKENS}


def validate(value):
    if isinstance(value, dict) and set(value) == {'tokens'}:
        value = {'mode': 'tokens', 'calls': DEFAULT_CALLS, **value}
    if not isinstance(value, dict) or set(value) != {'mode', 'calls', 'tokens'}:
        raise ValueError('请提供每日 Token 上限')
    if value['mode'] not in ('calls', 'tokens'):
        raise ValueError('无效的模型预算方式')
    if type(value['calls']) is not int or not 0 <= value['calls'] <= 1000:
        raise ValueError('旧版 calls 预算必须是 0 到 1000 的整数')
    limit = value['tokens']
    if limit is not None and (type(limit) is not int or not 0 <= limit <= 1_000_000_000):
        raise ValueError('tokens 预算必须是 0 到 1000000000 的整数，或选择不限 Token')
    # A saved zero-call limit explicitly stopped model use. Keep that stop across upgrades.
    tokens = 0 if value['mode'] == 'calls' and value['calls'] == 0 else value['tokens']
    return {**value, 'mode': 'tokens', 'tokens': tokens}


def topic_config(policy):
    return {'mode': policy.get('model_budget_mode', 'calls'), 'calls': policy.get('model_calls', DEFAULT_CALLS),
            'tokens': policy.get('model_tokens', LEGACY_TOKENS)}


def profile_config(limits):
    return validate({'mode': limits.get('model_budget_mode', 'calls'), 'calls': limits['model'],
                     'tokens': limits.get('model_tokens', LEGACY_TOKENS)})


def profile_fields(config):
    return {'model': config['calls'], 'model_budget_mode': config['mode'], 'model_tokens': config['tokens']}


def single_topic(db):
    return db.execute("SELECT count(*) FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id "
                      "WHERE t.archived=0 AND b.archived=0").fetchone()[0] == 1


def effective_topic_limit(db, policy):
    row = db.execute('SELECT tokens FROM topic_model_budget WHERE id=1').fetchone()
    return row[0] if row else policy['model_tokens']


def sync_legacy_topic(db, previous, policy):
    if previous['model_tokens'] != policy['model_tokens']:
        db.execute('INSERT INTO topic_model_budget VALUES (1,1,?,0) ON CONFLICT(id) DO UPDATE SET '
                   'tokens=excluded.tokens, version=version+1 WHERE explicit=0', (policy['model_tokens'],))


def _topic_snapshot(db):
    from .policy import stored_policy
    row = db.execute('SELECT version,tokens FROM topic_model_budget WHERE id=1').fetchone()
    if row:
        return {'version': row[0], 'config': {'tokens': row[1]}}
    policy = stored_policy(json.loads(db.execute('SELECT data FROM settings WHERE id=1').fetchone()[0]))
    return {'version': 0, 'config': {'tokens': policy['model_tokens']}}


def read_topic(store):
    with store.connection() as db:
        db.execute('BEGIN')
        return _topic_snapshot(db)


def save_topic(store, body):
    config = validate(body['config'])
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        writable = db.execute('SELECT 1 FROM directory.topics t JOIN directory.businesses b ON b.id=t.business_id '
                              'WHERE t.id=? AND b.id=? AND t.archived=0 AND b.archived=0',
                              (store.scope['id'], store.scope['business_id'])).fetchone()
        if not writable:
            raise ValueError('已归档主题配置为只读')
        current = _topic_snapshot(db)
        if type(body.get('version')) is not int or body['version'] != current['version']:
            raise ValueError('主题模型预算已变更，请刷新后保存')
        version = current['version'] + 1
        db.execute('INSERT OR REPLACE INTO topic_model_budget VALUES (1,?,?,1)', (version, config['tokens']))
        if single_topic(db):
            limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
            if not limits.get('_model_explicit') and profile_config(limits)['tokens'] != config['tokens']:
                limits.update(model_budget_mode='tokens', model_tokens=config['tokens'],
                              _model_revision=limits.get('_model_revision', 0) + 1)
                db.execute("UPDATE directory.preferences SET data=? WHERE id='limits'", (json.dumps(limits),))
        return {'version': version, 'config': {'tokens': config['tokens']}}


def synchronize(db, policy, *, topic_budget_changed):
    previous = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
    model = profile_config(previous)
    if not previous.get('_model_explicit') and topic_budget_changed:
        model = {**topic_config(policy), 'tokens': effective_topic_limit(db, policy)}
    limits = {**previous, **policy['limits'], **profile_fields(model), '_timezone': policy['timezone']}
    if model != profile_config(previous):
        limits['_model_revision'] = previous.get('_model_revision', 0) + 1
    db.execute("UPDATE directory.preferences SET data=? WHERE id='limits'", (json.dumps(limits),))


def read(store):
    from .model_budget_recovery import recover
    recover(store)
    from .model_budget_ledger import totals
    with store.connection() as db:
        limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
        from .policy import local_day
        day = local_day({'timezone': limits.get('_timezone', 'Asia/Shanghai')})
        used = totals(store, db, day, profile=True)
        used['calls'] = db.execute("SELECT coalesce(sum(amount),0) FROM directory.charges WHERE day=? AND kind='model' AND account_id=''", (day,)).fetchone()[0]
    return {'version': limits.get('_model_revision', 0), 'config': profile_config(limits), 'day': day, 'usage': used}


def save(store, body):
    config = validate(body['config'])
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
        version = limits.get('_model_revision', 0)
        if type(body.get('version')) is not int or body['version'] != version:
            raise ValueError('共享模型预算已变更，请刷新后保存')
        limits.update(profile_fields(config), _model_explicit=True, _model_revision=version + 1)
        db.execute("UPDATE directory.preferences SET data=? WHERE id='limits'", (json.dumps(limits),))
    return read(store)

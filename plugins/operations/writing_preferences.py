"""Topic-owned writing preferences. A manuscript keeps the version it started with."""
import json

from . import article_scores, writing_edit_decisions, writing_samples, writing_style as style_rules
from .business_run import active
from .login_status import PLATFORMS
from .operator_memory import identity
from .policy import now_iso
from .store import encoded
from .writing_drafts import DraftConflict

CHOICES = {
    'scene': [style_rules.AUTO, *style_rules.SCENES],
    'voice': ['跟随计划', '日常分享', '温柔叙述', '轻松幽默', '专业务实'],
    'length': ['灵活', '一句配文', '简短几句', '详细展开'],
    'headline': ['自然表达', '直接提问', '突出反差', '点明主题'],
    'visual': ['跟随计划', '生活实拍感', '简洁留白', '图解步骤'],
}
LIMITS = {'notes': 240, 'avoid': 120}
RECOMMENDED = {'voice': '口吻', 'length': '篇幅', 'headline': '标题', 'visual': '配图',
               'notes': '写作习惯', 'avoid': '避免使用'}
PLATFORM_NAMES = {key: name for key, name, _ in PLATFORMS}


def defaults(policy, platform):
    from .business_themes import BUSINESS_THEMES
    values = {key: choices[0] for key, choices in CHOICES.items()}
    theme = policy.get('business_theme')
    style = policy.get('style', '')
    preset = next((item['defaults']['style'] for item in BUSINESS_THEMES if item['id'] == theme), None)
    # A custom plan style is already passed verbatim to the writer.
    if style in ('', '真实、清楚、具体', preset):
        if theme in ('business-service', 'business-factory', 'business-education'):
            values.update(voice='专业务实', headline='点明主题')
        elif theme == 'business-personal':
            values.update(voice='日常分享')
    if platform == 'zhihu' and values['headline'] == '自然表达':
        values.update(headline='直接提问')
    if platform in ('weibo', 'douyin'):
        values.update(length='简短几句')
    return {**values, 'notes': '', 'avoid': ''}


def validate(values):
    if isinstance(values, dict):
        values = {'scene': style_rules.AUTO, **values}
    if not isinstance(values, dict) or set(values) != set(CHOICES) | set(LIMITS):
        raise ValueError('请检查创作偏好的字段')
    if any(values[key] not in options for key, options in CHOICES.items()):
        raise ValueError('请选择可用的风格选项')
    for key, limit in LIMITS.items():
        if not isinstance(values[key], str) or len(values[key]) > limit:
            raise ValueError(f'请把写作要求控制在 {limit} 字以内')
    return {key: text.strip() for key, text in values.items()}


def binding(store, db, policy, platform):
    from .operator_targets import account_identity
    from .web_control import scope_account
    scope = store.scope or {}
    slot = scope.get('account', '')
    if store.workspace and scope_account(store, db) != slot:
        raise DraftConflict('账号已切换，请刷新创作偏好')
    account = policy.get('account_id', '') if platform == 'xiaohongshu' else ''
    if store.workspace:
        account = account_identity(db, slot, platform) or account
    return scope.get('business_id'), scope.get('id'), slot, account, platform


def _load(db, key):
    row = db.execute("SELECT data FROM objects WHERE kind='writing_preferences' AND id=?",
                     ('writing-preferences:' + key,)).fetchone()
    return json.loads(row[0]) if row else None


def _migrate(store, db, policy, parts, key):
    # Legacy IDs included the display name. Claim pre-login settings only once.
    business, topic, slot, account, platform = parts
    names = [policy.get('topic')]
    if store.workspace:
        names.extend(r[0] for r in db.execute(
            'SELECT name FROM directory.assistant_aliases WHERE topic_id=?', (topic,)))
    legacy = [identity(business, topic, slot, account, name, platform) for name in names]
    if account:
        legacy.append(identity(business, topic, slot, '', platform))
        legacy.extend(identity(business, topic, slot, '', name, platform) for name in names)
    candidates = {'writing-preferences:' + old for old in legacy}
    found = db.execute("SELECT data FROM objects WHERE kind='writing_preferences' AND id IN "
                       "(SELECT value FROM json_each(?))", (encoded(list(candidates)),))
    records = {record['key']: record for record in (json.loads(row[0]) for row in found)}
    for old in legacy:
        if old not in records:
            continue
        record = records[old]
        record.update(key=key, prior_keys=[*record.get('prior_keys', []), old])
        db.execute("UPDATE OR IGNORE objects SET id=?,data=? WHERE kind='writing_preferences' AND id=?",
                   ('writing-preferences:' + key, encoded(record), 'writing-preferences:' + old))
        return _load(db, key)
    return None


def read(store, db, policy, platform):
    parts = binding(store, db, policy, platform)
    business, _, slot, account, _ = parts
    key = identity(*parts)
    current = _load(db, key)
    if not current and active(store, db):
        current = _migrate(store, db, policy, parts, key)
    shared_key = 'writing-default:' + identity(business, slot, account, platform)
    shared = None
    if store.workspace and account:
        row = db.execute('SELECT data FROM directory.preferences WHERE id=?', (shared_key,)).fetchone()
        if row:
            shared = json.loads(row[0])
    if not current:
        current = {'key': key, 'revision': 0, 'history': [], 'ignored': []}
    current.setdefault('own', current['revision'] > 0)
    current['inherited'] = bool(shared and not current['own'])
    if not current['own']:
        current['values'] = shared or defaults(policy, platform)
    current['values'].setdefault('scene', style_rules.AUTO)
    current['shared_key'] = shared_key if store.workspace and account else None
    current['shared'] = shared
    return current


def writing_inputs(store, policy, platform, text):
    skill, refs, scores, _ = _inputs(store, policy, platform, text, formal=False)
    return skill, refs, scores


def formal_inputs(store, policy, text):
    return _inputs(store, policy, 'xiaohongshu', text, formal=True)


def compose_inputs(db, current, policy, platform, text, *, formal=False, rows=None):
    from .training import memory
    from .training import examples

    if rows is None:
        rows = style_rules.article_rows(db, current, policy, platform)
    rows = writing_samples.usable(rows)
    refs = examples.collect(db, current, policy, platform, rows=rows)
    scores = article_scores.evidence(current, rows, current['values']['scene'], text)
    skill = style_rules.compose(current, platform, text, refs)
    if not formal:
        memory.inject(db, skill, current, policy)
    return skill, refs, scores


def _inputs(store, policy, platform, text, *, formal):
    from .training import application

    with store.connection() as db:
        current = read(store, db, policy, platform)
        skill, refs, scores = compose_inputs(db, current, policy, platform, text, formal=formal)
        if formal:
            active_strategy = current.get("creation", {}).get("mode", "legacy") != "legacy"
            return skill, refs, scores, application.prepare(db, current, policy, platform, all_scenes=active_strategy)
        return skill, refs, scores, {}


def snapshot(store, policy, platform='xiaohongshu', *, text=''):
    return writing_inputs(store, policy, platform, text)[0]


def instructions(skill):
    if not skill:
        return {}
    return {k: v for k, v in skill.items() if k not in ('scope', 'rating_lesson', 'rating_count')
            and v and v not in ('跟随计划', '灵活')}


def platforms(store, db):
    names = dict(PLATFORM_NAMES)
    if store.workspace:
        from .training import sites
        names.update(sites.available(store, db))
        for row in db.execute("SELECT data FROM directory.resources WHERE kind='candidate' AND business_id=? "
                              "AND json_extract(data,'$.topic_id')=?",
                              (store.scope['business_id'], store.scope['id'])):
            item = json.loads(row[0])
            if not item["platform"].startswith("manual-"):
                names.setdefault(item['platform'], item['name'])
    return names


def checked(store, db, platform, version, policy):
    names = platforms(store, db)
    from .training import sites
    website = isinstance(platform, str) and platform.startswith("manual-")
    if website and platform not in names:
        raise DraftConflict(sites.STALE)
    if not isinstance(platform, str) or platform not in names:
        raise ValueError('请选择当前主题的平台')
    if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != version:
        raise DraftConflict('运营计划已变化，请刷新')
    current = read(store, db, policy, platform)
    from .session_authority import revision
    generation = revision(db, 'binding', store.scope['business_id']) if store.workspace else 0
    stamp = identity(current['key'], current['revision'], current['ignored'], current.get('feedback'), current.get('scores'), current['shared'], version,
                     (store.scope or {}).get('run_epoch'), generation, current.get('creation_version', 0))
    # The same author can return after a different platform account used the
    # slot. Also invalidate a view after ignoring and reopening the same idea.
    login = revision(db, 'scheduled_login', store.scope['account'] + ':' + platform) if store.workspace else 0
    if login or current.get('edit_decision_revision'):
        stamp = identity(stamp, current.get('edit_decision_revision', 0), login)
    if website:
        _, binding_stamp = sites.target(store, db, platform)
        stamp = identity(stamp, binding_stamp)
    return current, names, stamp


def editor(store, db, platform, version, policy, body=None, *, article=None, recent=False):
    current, names, stamp = checked(store, db, platform, version, policy)
    rows = style_rules.article_rows(db, current, policy, platform, recent=recent, article=article)
    selected = set(current.get('feedback', {})) | set(current.get('scores', {}))
    if selected:
        # Bind decisions to the actual reference editions, not the latest 50 picker results.
        stamp = identity(stamp, {k: (row['revision'], row['scene'], row['support'])
                                 for k, row in rows.items() if k in selected})
    if body is not None and (stamp != body.get('stamp') or not active(store, db)):
        raise DraftConflict('账号、主题、偏好或参考依据已变化，请刷新后重试')
    return current, names, stamp, rows


def catalog(store, platform, article=None):
    from . import writing_outcomes
    from .creative_profile import view
    from .writing_learning import suggestions
    version, policy = store.policy()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        current, names, stamp, articles = editor(store, db, platform, version, policy, article=article, recent=not article)
        report = writing_outcomes.collect(store, db, current, policy, platform) if not article else None
        ideas = suggestions(current, report)
        feedback = style_rules.ratings(current, articles)
        scores = article_scores.valid(current, articles)
        counted = {key: score for key, score in scores.items() if not articles[key].get('unavailable')}
        enabled = active(store, db)
        from .operator_targets import account_identity
        account = account_identity(db, store.scope['account'], platform) if store.workspace else ''
        if not account and platform == 'xiaohongshu':
            account = policy.get('account_id', '')
    return {**writing_outcomes.display(report), **(view(current, policy) if platform == 'xiaohongshu' and not article else {}),
            'articles': [{k: v for k, v in row.items() if k not in ('body', 'traits', 'support', 'body_key')} for row in articles.values()
                         if not article or row['id'] == article],
            'scores': {key: {k: m[k] for k in ('score', 'tags', 'note')} for key, m in scores.items()
                       if not article or key == article},
            'score_options': article_scores.OPTIONS, 'score_summary': article_scores.summary(counted),
            'feedback': {key: value for key, value in feedback.items() if not article or key == article}, 'inherited': current['inherited'], 'can_share': bool(current['shared_key']),
            'has_shared': bool(current['shared']), 'scenes': style_rules.SCENES,
            'account_hint': '账号尾号 ' + account[-4:] if account else '尚未识别账号',
            'platform': platform, 'platforms': names, 'stamp': stamp, 'choices': CHOICES,
            'topic': policy['topic'] or '未设置主题', 'business': (store.scope or {}).get('business_name', ''),
            'plan_style': policy['style'], 'audience': policy['audience'], 'active': enabled,
            'revision': current['revision'], 'values': current['values'], 'suggestions': ideas,
            'edit_decisions': writing_edit_decisions.display(current) if not article else [],
            'current_reason': current.get('reason', '') if current['own'] and not article else '',
            'history': list(reversed(current['history']))}


def _share(db, current, action):
    if not current['shared_key']:
        raise ValueError('请先确认平台账号')
    if action == 'share':
        shared = {**current['values'], 'scene': style_rules.AUTO}
        db.execute('INSERT OR REPLACE INTO directory.preferences VALUES (?,?)',
                   (current['shared_key'], encoded(shared)))
    else:
        db.execute('DELETE FROM directory.preferences WHERE id=?', (current['shared_key'],))


def _save(store, db, current, policy, platform, body):
    from . import writing_outcomes

    values = validate(body.get('values'))
    if body.get('recommended', False) is False:
        if 'recommended_fields' in body or 'recommendation_stamp' in body:
            raise ValueError('请确认采纳的推荐项目')
        return values, '手动保存'
    if body['recommended'] is not True:
        raise ValueError('请确认是否采纳推荐')
    writing_outcomes.recommendation(store, db, current, policy, platform, body, values['scene'])
    if 'recommended_fields' not in body:
        return values, '采纳 AI 推荐'
    fields = body['recommended_fields']
    if (not isinstance(fields, list) or not 1 <= len(fields) <= len(RECOMMENDED)
            or any(not isinstance(k, str) or k not in RECOMMENDED or values[k] == current['values'][k] for k in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError('请核对实际采纳的推荐项目')
    return values, '采纳 AI 推荐 · ' + '、'.join(label for k, label in RECOMMENDED.items() if k in fields)


def _change(current, body, report):
    from .writing_learning import suggestions
    action = body.get('action')
    if action == 'undo_edit_decision':
        return writing_edit_decisions.undo(current, body)
    if action == 'restore':
        if type(body.get('revision')) is not int:
            raise ValueError('请选择历史版本')
        prior = next((row for row in current['history'] if row['revision'] == body.get('revision')), None)
        if not prior:
            raise ValueError('未找到此版本')
        values, reason = validate(prior['values']), '恢复版本 ' + str(prior['revision'])
    elif action in ('accept', 'ignore'):
        idea = next((row for row in suggestions(current, report) if row['id'] == body.get('suggestion')), None)
        if not idea:
            raise DraftConflict('学习建议已变化，请刷新')
        writing_edit_decisions.record(current, idea, action)
        values = {**current['values'], **idea['changes']} if action == 'accept' else current['values']
        reason = idea['evidence']
    else:
        raise ValueError('未知的偏好操作')
    return values, reason


def update(store, body):
    from . import writing_outcomes
    version, policy = store.policy()
    platform = body.get('platform')
    action = body.get('action')
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        current, _, _, rows = editor(store, db, platform, version, policy, body, article=body.get('article'))
        values = current['values']
        report = None
        if action in ('outcome', 'edit_focus', 'accept', 'ignore'):
            report = writing_outcomes.collect(store, db, current, policy, platform)
            if 'outcome_stamp' in body:
                writing_outcomes.check(report, body['outcome_stamp'])
        handlers = {'feedback': style_rules.rate, 'score': article_scores.save}
        if action == 'save':
            values, reason = _save(store, db, current, policy, platform, body)
        elif action in ('outcome', 'edit_focus'):
            writing_outcomes.toggle(current, body, report)
        elif action in handlers:
            handlers[action](current, body, rows)
        elif action in ('creation', 'creative_reference', 'creative_edit'):
            from .creative_profile import update as update_creation
            update_creation(db, policy, current, body)
        elif action in ('share', 'unshare'):
            _share(db, current, action)
        else:
            values, reason = _change(current, body, report)
        if values != current['values']:
            entry = {'revision': current['revision'], 'values': current['values'],
                     'time': current.get('time'), 'reason': current.get('reason', '初始偏好')}
            current['history'] = [*current['history'], entry][-20:]
            current.update(own=True, values=values, revision=current['revision'] + 1, time=now_iso(), reason=reason)
        persist(db, current)
    return catalog(store, platform, body.get("article") if body.get("single") else None)


def persist(db, current):
    for field in ('shared', 'shared_key', 'inherited'):
        current.pop(field)
    db.execute("INSERT INTO objects VALUES (?, 'writing_preferences', ?, ?) "
               "ON CONFLICT(id) DO UPDATE SET data=excluded.data",
               ('writing-preferences:' + current['key'], encoded(current), now_iso()))

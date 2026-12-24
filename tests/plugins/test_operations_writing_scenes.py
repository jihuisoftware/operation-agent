"""Behavior of topic styles across account changes and writing sessions."""
import json

import pytest

from plugins.operations import content, content_edits, model, writing_learning, writing_preferences as prefs
from plugins.operations.store import Store
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins.operations_support import editorial_outline, mock_writing_session
from tests.plugins.test_operations_content_writer import setup, draft, response
from tests.plugins.test_operations_writing_preferences import save


def bind(store, account):
    with store.connection() as db:
        db.execute('UPDATE directory.accounts SET identity=? WHERE id=?', (account, store.scope['account']))


def test_prelogin_style_follows_first_login_and_rename_but_not_another_account(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    original = save(store, notes='先讲细节')
    bind(store, 'one')
    first = prefs.catalog(store, 'xiaohongshu')
    assert first['values']['notes'] == '先讲细节'
    with pytest.raises(DraftConflict):
        prefs.update(store, {**original, 'action': 'save'})
    version, policy = store.policy()
    store.configure({**policy, 'topic': '新名字'}, version)
    assert prefs.catalog(store, 'xiaohongshu')['history'] == original['history']
    bind(store, 'two')
    assert not prefs.catalog(store, 'xiaohongshu')['values']['notes']


def test_feedback_and_scene_in_real_writer_and_preview(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    key = store.put('content', {'title': '我的笔记', 'body': '袋子一响，它就跳起来。'})
    current = save(store, scene='日常记录')
    marked = prefs.update(store, {**current, 'action': 'feedback', 'article': key,
                                  'rating': 'reference', 'text_key': current['articles'][0]['text_key']})
    turns = []

    def provider(**kwargs):
        data = json.loads(kwargs['messages'][1]['content'])
        turns.append(data['writing_skill'])
        if data['writing_stage'] == 'writing_outline':
            return response({**editorial_outline(data), 'scene': '知识科普'})
        return response(draft())

    mock_writing_session(monkeypatch, provider)
    content.produce_content(store, policy, day, 1)
    assert all(s['scene'] == '日常记录' and s['examples'][0]['body'].startswith('袋子') for s in turns)
    monkeypatch.setattr(model, 'generate', lambda *args, **kw: turns.append(args[4]['writing_skill']) or
                        {'title': '试写', 'body': '它跳了起来。'})
    writing_learning.generate(store, {**marked, 'mode': 'preview', 'seed': '今天的事'})
    assert turns[-1]['examples'] == turns[0]['examples']
    with store.connection() as db:
        db.execute("UPDATE objects SET kind='recycled_content' WHERE id=?", (key,))
    assert not prefs.catalog(store, 'xiaohongshu')['feedback']
    assert not prefs.snapshot(store, policy).get('examples')


def test_shortening_long_articles_does_not_imply_short_captions(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    skill = prefs.snapshot(store, store.policy()[1])
    for _ in range(3):
        article = {'body': '文' * 800, 'writing_skill': skill, 'production_input': 'generated'}
        key = store.put('content', article)
        with store.connection() as db:
            content_edits.write(db, key, article, {'body': '文' * 550, 'writing_draft_id': 'draft'})
    assert not prefs.catalog(store, 'xiaohongshu')['suggestions']


def test_account_default_is_opt_in_and_does_not_override_independent_topics(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    bind(store, 'first')
    saved = save(store, scene='互动求助', notes='先说细节')
    other = store.workspace.create('另一主题', business=store.scope['business_id'])
    second = store.workspace.store(other['business_id'], other['topic_id'])
    assert not prefs.catalog(second, 'xiaohongshu')['values']['notes']
    prefs.update(store, {**saved, 'action': 'share'})
    inherited = prefs.catalog(second, 'xiaohongshu')
    assert inherited['inherited'] and inherited['values']['notes'] == '先说细节'
    assert inherited['values']['scene'] == '自动判断'
    save(second, notes='直接给结果')
    prefs.update(store, {**prefs.catalog(store, 'xiaohongshu'), 'action': 'unshare'})
    assert prefs.catalog(second, 'xiaohongshu')['values']['notes'] == '直接给结果'


def test_auto_scene_follows_the_outline_and_keeps_examples_out_of_publication(tmp_path, monkeypatch):
    store, policy, day = setup(tmp_path, monkeypatch)
    for name in ['为什么会这样', '新品发布', '晒宠日常']:
        key = store.put('content', {'title': name, 'body': '范文专有内容' * 100})
        current = prefs.catalog(store, 'xiaohongshu')
        item = next(x for x in current['articles'] if x['id'] == key)
        prefs.update(store, {**current, 'action': 'feedback', 'article': key,
                             'rating': 'reference', 'text_key': item['text_key']})

    def provider(**kwargs):
        data = json.loads(kwargs['messages'][1]['content'])
        if data['writing_stage'] == 'writing_outline':
            return response({**editorial_outline(data), 'scene': '知识科普'})
        skill = data['writing_skill']
        assert skill['scene'] == '知识科普'
        assert len(skill['examples']) == 2 and skill['examples'][0]['title'] == '为什么会这样'
        assert len(skill['examples'][0]['body']) <= 220
        return response(draft())

    mock_writing_session(monkeypatch, provider)
    result = content.produce_content(store, policy, day, 1)
    saved = next(c for c in store.objects('content') if c['id'] == result['content_id'])
    assert saved['writing_skill']['scene'] == '知识科普'
    assert '范文专有内容' not in str(saved)


def test_legacy_style_migrates_with_history_and_outdated_examples_are_excluded(tmp_path, monkeypatch):
    from plugins.operations.operator_memory import identity

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    version, policy = store.policy()
    old_key = identity(store.scope['business_id'], store.scope['id'], store.scope['account'], '',
                       policy['topic'], 'xiaohongshu')
    legacy = {**prefs.defaults(policy, 'xiaohongshu'), 'avoid': '夸张'}
    legacy.pop('scene')
    record = {'key': old_key, 'values': legacy, 'history': [], 'revision': 3, 'ignored': []}
    store.put('writing_preferences', record, 'writing-preferences:' + old_key)
    store.configure({**policy, 'topic': '新名称'}, version)
    bind(store, 'account')
    key = store.put('content', {'title': '第一周', 'body': '秋天的风', 'writing_skill': {'scope': old_key}})
    current = prefs.catalog(store, 'xiaohongshu')
    assert current['values']['avoid'] == '夸张' and current['revision'] == 3
    request = {**current, 'action': 'feedback', 'article': key, 'rating': 'reference',
               'text_key': current['articles'][0]['text_key']}
    marked = prefs.update(store, request)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.body','已替换') WHERE id=?", (key,))
    assert not prefs.snapshot(store, store.policy()[1]).get('examples')
    with pytest.raises(DraftConflict):
        prefs.update(store, {**request, 'stamp': marked['stamp']})


def test_rating_informs_recommendation_without_sending_the_manuscript(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    key = store.put('content', {'title': '今天出门了吗？', 'body': '只属于这一篇的正文'})
    current = prefs.catalog(store, 'xiaohongshu')
    liked = prefs.update(store, {**current, 'action': 'feedback', 'article': key, 'rating': 'like',
                                 'text_key': current['articles'][0]['text_key']})

    def recommend(_store, _policy, _day, _instruction, data, **opts):
        assert data['写法反馈'][0]['反馈'] == 'like'
        assert '只属于这一篇的正文' not in str(data)
        return {'values': data['当前偏好']}

    monkeypatch.setattr(model, 'generate', recommend)
    writing_learning.generate(store, {**liked, 'mode': 'suggest'})
    bind(store, 'one')
    assert prefs.catalog(store, 'xiaohongshu')['feedback'][key]['rating'] == 'like'
    bind(store, 'two')
    assert prefs.catalog(store, 'xiaohongshu')['feedback'] == {}

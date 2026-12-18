"""Working drafts remain isolated from immutable publication and retain evidence."""
import uuid

import pytest

from plugins.operations import writing_drafts as drafts, writing_submission as submission
from plugins.operations.writing_document import from_plain, validate, project
from plugins.operations.store import Store
from tests.plugins import test_operations_content_review as support

cover_manuscript = support.manuscript


def request(**values):
    return {'request_id': uuid.uuid4().hex, **values}


def test_long_incomplete_draft_cas_and_idempotency_survive_reopening(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    created = drafts.create(store, request())
    data = drafts.detail(store, created['id'])
    body = request(**drafts.fields(data), expected_revision=1)
    body['document'] = from_plain('长文章' * 10000)
    saved = drafts.save(store, data['id'], body)
    assert saved['revision'] == 2
    assert drafts.save(Store(), data['id'], body) == saved
    with pytest.raises(drafts.DraftConflict):
        drafts.save(store, data['id'], request(**drafts.fields(data), expected_revision=1))
    assert len(project(drafts.detail(store, data['id'])['document'])['body']) == 30000
    assert not store.objects('content') and not store.objects('action')
    with pytest.raises(ValueError):
        submission.submit(store, data['id'], request(expected_revision=2, version=0))


def test_original_submit_is_idempotent_and_reuses_content_after_working_draft_save(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    from plugins.operations import designer_render
    def unavailable():
        raise ValueError("请在当前配置中启用封面设计插件")
    monkeypatch.setattr(designer_render, "check_plugin", unavailable)
    created = drafts.create(store, request())
    data = drafts.detail(store, created['id'])
    fields = {**drafts.fields(data), 'title': '原创实践', 'document': from_plain('今天分享我的实践经验。'), 'original': True}
    drafts.save(store, data['id'], request(**fields, expected_revision=1))
    body = request(expected_revision=2, version=0)
    first = submission.submit(store, data['id'], body)
    second = submission.submit(store, data['id'], request(expected_revision=2, version=0))
    assert first['content_id'] == second['content_id']
    assert drafts.listing(store)['items'] == []
    content = store.objects('content')[0]
    assert content['editor_document'] == fields['document'] and content['source_ids'] == []
    assert content['authorship']['declared'] and content['state'] == 'needs_material'
    assert not content['asset_ids'] and '插件' in content['cover_error']
    drafts.save(store, data['id'], request(**{**fields, 'title': '修改标题'}, expected_revision=2))
    assert [row['id'] for row in drafts.listing(store)['items']] == [data['id']]
    assert store.objects('content')[0] == content
    assert not store.objects('content_release')
    changed = submission.submit(store, data['id'], request(expected_revision=3, version=0))
    child = next(row for row in store.objects('content') if row['id'] == changed['content_id'])
    assert child['revision_root_id'] == content['id']
    assert changed['content_id'] == first['content_id']
    assert len(store.objects('content')) == 1
    assert child['title'] == '修改标题'
    assert store.objects('content_edit_history')[0]['content']['title'] == content['title']


def test_derived_draft_cannot_erase_provenance(cover_manuscript):
    store, _, _, parent = cover_manuscript
    created = drafts.create(store, request(from_content=parent['id']))
    data = drafts.detail(store, created['id'])
    assert data['source_ids'] == parent['source_ids']
    with pytest.raises(ValueError, match='原稿依据'):
        drafts.save(store, data['id'], request(**{**drafts.fields(data), 'original': True, 'source_ids': []}, expected_revision=1))
    result = submission.submit(store, data['id'], request(expected_revision=1, version=1))
    child = next(row for row in store.objects('content') if row['id'] == result['content_id'])
    assert child['analysis_context'] == parent['analysis_context']
    assert child['id'] == parent['id']
    assert len(store.objects('content')) == 1


def test_projection_keeps_literal_legacy_text_and_orders_images():
    document = from_plain('# 标题\n**不是 Markdown**\n<script>原文</script>', ['a', 'b', 'a'])
    result = project(validate(document), 'b')
    assert result['body'] == '# 标题\n**不是 Markdown**\n<script>原文</script>'
    assert result['asset_ids'] == ['b', 'a']
    document['content'].append({'type': 'uploadPlaceholder', 'attrs': {'name': '外链图', 'id': 'x', 'state': 'external'}})
    assert project(validate(document))['pending_images'] == ['外链图']
    with pytest.raises(ValueError):
        validate({'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '链接', 'marks': [{'type': 'link', 'attrs': {'href': 'javascript:alert(1)'}}]}]}]})


def test_shared_projection_fixture():
    import json
    from pathlib import Path
    fixture = json.loads((Path(__file__).parents[2] / 'apps/desktop/src/plugins/operations/writing/fixtures/document.json').read_text())
    projected = project(validate(fixture['document']), fixture['cover'])
    assert {key: projected[key] for key in fixture['expected']} == fixture['expected']


def test_private_draft_api_scope_and_summary_payload(cover_manuscript):
    from starlette.testclient import TestClient
    from hermes_cli import web_server
    store, _, _, parent = cover_manuscript
    scope = {'business_id': store.scope['business_id'], 'topic_id': store.scope['id']}
    path = '/api/plugins/operations/content/writing-drafts'
    with TestClient(web_server.app) as client:
        assert client.get(path, params=scope).status_code == 401
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        seed = client.get(path + '/from-content/' + parent['id'], params=scope)
        assert seed.status_code == 200 and not store.objects('writing_draft')
        draft = seed.json()
        first = request(from_content=parent['id'], from_revision=draft['origin']['content_revision'],
                        first_save={**drafts.fields(draft), 'title': '修改路线'})
        created = client.post(path, params=scope, json=first)
        assert created.status_code == 200, created.text
        identity = created.json()['id']
        detail = client.get(path + '/' + identity, params=scope)
        assert detail.status_code == 200 and detail.json()['source_ids'] == parent['source_ids']
        listing = client.get(path, params=scope).json()
        assert listing['items'][0]['id'] == identity and 'document' not in listing['items'][0]
        assert client.post(path, params=scope, json=first).json()['id'] == identity
        result = client.post(path + '/' + identity + '/submit', params=scope,
                             json=request(expected_revision=1, version=1))
        assert result.json()['content_id'] == parent['id']
        assert not client.get(path, params=scope).json()['items']
        invalid = client.get(path + '/' + identity, params={**scope, 'topic_id': 'unrelated'})
        assert invalid.status_code in (400, 403, 404)


def test_concurrent_submit_different_requests_share_one_revision(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    identity = drafts.create(store, request())['id']
    data = drafts.detail(store, identity)
    fields = {**drafts.fields(data), 'title': '并发提交', 'document': from_plain('同一修订只生成一份正式稿。'), 'original': True}
    drafts.save(store, identity, request(**fields, expected_revision=1))
    # Pre-generate cover assets to isolate the submission race from artwork creation.
    ready = submission.build(store, drafts.detail(store, identity), *store.policy())
    gate = Barrier(2)
    def build(*_):
        gate.wait(timeout=10)
        return dict(ready)
    monkeypatch.setattr(submission, 'build', build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submission.submit, store, identity, request(expected_revision=2, version=0)) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert results[0]['content_id'] == results[1]['content_id']
    assert len(store.objects('content')) == 1


def test_pending_image_and_revoked_asset_block_submit_but_not_saving(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = Store()
    identity = drafts.create(store, request())['id']
    data = drafts.detail(store, identity)
    document = from_plain('正文完整')
    document['content'].append({'type': 'uploadPlaceholder', 'attrs': {'id': 'upload', 'name': '上传失败', 'state': 'failed'}})
    fields = {**drafts.fields(data), 'title': '检查图片', 'document': document, 'original': True}
    drafts.save(store, identity, request(**fields, expected_revision=1))
    with pytest.raises(ValueError, match='图片未上传'):
        submission.submit(store, identity, request(expected_revision=2, version=0))
    fields['document'] = from_plain('正文完整', ['revoked'])
    drafts.save(store, identity, request(**fields, expected_revision=2))
    with pytest.raises(ValueError):
        submission.submit(store, identity, request(expected_revision=3, version=0))
    assert not store.objects('content')


def test_first_save_is_atomic_and_legacy_empty_drafts_are_filtered(tmp_path):
    store = Store(tmp_path / 'drafts.db')
    legacy = drafts.create(store, request())
    data = drafts.fields(drafts.detail(store, legacy['id']))
    empty = request(id='scratch', first_save={**data, 'title':'  ', 'document':from_plain('　\n')})
    with pytest.raises(ValueError, match='再保存'):
        drafts.create(store, empty)
    assert drafts.listing(store)['items'] == []
    assert len(store.objects('writing_draft')) == 1
    body = request(id='scratch', first_save={**data, 'document':from_plain('只有正文')})
    ack = drafts.create(store, body)
    assert drafts.create(store, body) == ack
    assert [r['id'] for r in drafts.listing(store)['items']] == ['scratch']
    with pytest.raises(ValueError, match='再保存'):
        drafts.save(store, 'scratch', request(**data, expected_revision=ack['revision']))
    assert drafts.detail(store, 'scratch')['document'] == from_plain('只有正文')


def edit(store, parent, title):
    item = drafts.create(store, request(from_content=parent['id']))
    detail = drafts.detail(store, item['id'])
    drafts.save(store, item['id'], request(**{**drafts.fields(detail), 'title': title}, expected_revision=1))
    return item['id']


def test_multiple_edits_submit_independently_and_require_fresh_consent(cover_manuscript):
    store, _, _, parent = cover_manuscript
    first, second, third = [edit(store, parent, title) for title in ('路线一', '路线二', '路线三')]
    assert {row['id']: row['edit_number'] for row in drafts.listing(store)['items']} == {first: 1, second: 2, third: 3}
    body = dict(expected_revision=2, version=1)
    assert submission.submit(store, first, request(**body))['content_id'] == parent['id']
    assert {row['id'] for row in drafts.listing(store)['items']} == {second, third}
    choice = drafts.detail(store, second)['submission_target']
    assert choice['state'] == 'changed'
    with pytest.raises(drafts.DraftConflict):
        submission.submit(store, second, request(**body))
    result = submission.submit(store, second, request(**body, mode='update', target_revision=choice['revision']))
    assert result['updated_in_place']
    with pytest.raises(drafts.DraftConflict):
        submission.submit(store, third, request(**body, mode='update', target_revision=choice['revision']))
    assert [row['id'] for row in drafts.listing(store)['items']] == [third]
    result = submission.submit(store, third, request(**body, mode='new'))
    assert result['content_id'] != parent['id']
    assert {c['title'] for c in store.objects('content')} == {'路线二', '路线三'}
    assert drafts.listing(store)['items'] == []


def test_deleting_article_preserves_edits_and_copy_with_evidence(cover_manuscript):
    from tests.plugins.test_operations_recycle import move, target
    store, _, _, parent = cover_manuscript
    first = edit(store, parent, '保留的改稿')
    copy = drafts.create(store, request(copy_from=first))['id']
    move(store.workspace, **target(store, kind='works', items=[{'kind':'content','id':parent['id']}]))
    assert {r['id'] for r in drafts.listing(store)['items']} == {first, copy}
    assert drafts.detail(store, first)['submission_target']['state'] == 'missing'
    with pytest.raises(drafts.DraftConflict):
        submission.submit(store, first, request(expected_revision=2, version=1))
    submission.submit(store, first, request(expected_revision=2, version=1, mode='new'))
    submission.submit(store, copy, request(expected_revision=1, version=1))
    assert len(store.objects('content')) == 2
    for article in store.objects('content'):
        assert article['analysis_context'] == parent['analysis_context']
        assert article['source_ids'] == parent['source_ids']
        assert 'parent_content_id' not in article


def test_legacy_drafts_paginate_without_collapsing_edits(tmp_path):
    store = Store(tmp_path / 'old-drafts.db')
    with store.connection() as db:
        from plugins.operations.writing_origin import initial
        for i in range(36):
            data = initial(db, {})
            origin = {'content_id': 'same-article', 'content_revision': str(i)}
            data.update(id=f'draft-{i:02d}', title='同名文章', revision=2, archived=False,
                        created='2026-12-01', updated='2026-12-01', origin=origin)
            drafts.store_draft(db, data)
    page = drafts.listing(store)
    second = drafts.listing(store, page['next'])
    assert len(page['items']) == 30 and not second['next']
    assert len({row['id'] for row in page['items'] + second['items']}) == 36


def test_old_copy_survives_changed_cover_and_recycled_original(cover_manuscript):
    from plugins.operations.content_edits import write
    from tests.plugins.test_operations_recycle import move, target

    store, _, _, parent = cover_manuscript
    source = drafts.create(store, request(from_content=parent['id']))['id']
    assert not drafts.listing(store)['items']
    with store.connection() as db:
        write(db, parent['id'], parent, {**parent, 'asset_ids': []})
    copy = drafts.create(store, request(copy_from=source))['id']
    # Old copies predate the evidence snapshot and reference the earlier cover.
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.source_evidence') WHERE id=?", (drafts.key(copy),))
    move(store.workspace, **target(store, kind='works', items=[{'kind': 'content', 'id': parent['id']}]))
    result = submission.submit(store, copy, request(expected_revision=1, version=1))
    assert not result['updated_in_place'] and result['content_id'] != parent['id']
    assert store.objects('content')[0]['asset_ids'] == parent['asset_ids']
    assert not drafts.listing(store)['items']


def test_new_edit_keeps_evidence_after_permanent_removal(cover_manuscript):
    from plugins.operations.recycle import change
    from tests.plugins.test_operations_recycle import move, target

    store, _, _, parent = cover_manuscript
    draft = edit(store, parent, '另一条路线')
    receipt = move(store.workspace, **target(store, kind='works', items=[{'kind': 'content', 'id': parent['id']}]))
    change(store.workspace, {'action': 'purge', 'id': receipt, 'confirmed': True})
    result = submission.submit(store, draft, request(expected_revision=2, version=1, mode='new'))
    assert result['content_id'] != parent['id']
    assert store.objects('content')[0]['analysis_context'] == parent['analysis_context']

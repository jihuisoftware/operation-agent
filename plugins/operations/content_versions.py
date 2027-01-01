"""Human edits replace the current manuscript while retaining its evidence and audit history."""
import hashlib
import json
import re

from .content_release import fingerprint, manuscript, validate, load
from . import creative_preview, publication_sources
from .policy import local_day, now_iso
from .store import encoded

EDITABLE = ('title', 'body', 'asset_ids', 'source_ids')


def replay(db, key, digest):
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='content_version_request'", (key,)).fetchone()
    if not row:
        return None
    value = json.loads(row[0])
    if value['digest'] != digest:
        raise ValueError('同一保存请求不能修改稿件内容')
    return value['result']


def proposed(store, parent, body, policy, version, *, design_cover=True):
    value = {key: body.get(key, parent.get(key, [] if key.endswith('_ids') else '')) for key in EDITABLE}
    if 'authorship' in parent:
        value['authorship'] = parent['authorship']
    from .content import validate_content
    with store.connection() as db:
        db.execute("BEGIN")
        signatures = publication_sources.snapshot(db, policy, value, parent=parent)
    assets = [row for row in store.objects('asset') if row.get('authorized') and not row.get('revoked')]
    validate_content(value, [{"id": key} for key in signatures], assets)
    publication_sources.bind(value, parent, signatures)
    from .content_revision import revised_cover
    from .content_cover import with_candidate
    if design_cover:
        value = (revised_cover(store, parent, value, regenerate_magazine=False)
                 if value['asset_ids'] == parent.get('asset_ids') else with_candidate(store, value, parent))
    elif body.get('cover_error'):
        value['cover_error'] = body['cover_error']
    if 'cover_origin' not in value and value['asset_ids']:
        cover = next((row for row in assets if row['id'] == value['asset_ids'][0]), {})
        value['cover_origin'] = 'generated_typography' if cover.get('generated_typography') else 'designer' if cover.get('designer_cover') else 'user_selected'
    if parent.get('editor_document') and value['body'] == parent['body']:
        value.update(editor_document=parent['editor_document'], editor_document_version=parent['editor_document_version'])
    if (parent.get('selected_topic') or {}).get('creative_brief'):
        value["require_operator_release"] = True
    for key in ('analysis_context', 'selected_topic'):
        if key in parent and key not in value:
            value[key] = parent[key]
    value.update(parent_content_id=parent['id'], revision_root_id=parent.get('revision_root_id') or parent['id'],
                 manual_revision=True, manual=True, version=version, scope_topic=policy['topic'],
                 day=parent.get('day', local_day(policy)) if value.get('analysis_context') else local_day(policy),
                 created=now_iso(), ready=bool(value['asset_ids']), state='pending_review' if value['asset_ids'] else 'needs_material', quality={'pass': None, 'reason': '内容已编辑，等待重新审核'})
    from .industry import check_public_context
    check_public_context(store, value, policy, value['day'])
    return value


def create(store, identity, body):
    request = body.get('request_id')
    if not isinstance(request, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', request):
        raise ValueError('保存请求标识无效')
    allowed = {*EDITABLE, 'editor_document', 'designer_job_id', 'preview_edit', 'request_id', 'version', 'content_revision',
               'cancel_original_schedule', 'expected_release_revision', 'feedback_version'}
    if set(body) - allowed:
        raise ValueError('依据与版本关联由服务端继承，不能由请求修改')
    if type(body.get('cancel_original_schedule', False)) is not bool:
        raise ValueError('取消原排期参数无效')
    key = 'content-version-request:' + request
    digest = hashlib.sha256(encoded({'parent': identity, 'body': body}).encode()).hexdigest()
    with store.connection() as db:
        previous = replay(db, key, digest)
    if previous:
        return previous
    version, policy = store.policy()
    parent = manuscript(store, identity)
    if body.get('version') != version or body.get('content_revision') != fingerprint(parent):
        raise ValueError('原稿或规则已变化，请刷新后编辑')
    value, revisions = _prepare_edit(store, parent, body, policy, version)
    signatures = validate(store, value, require_assets=False)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = replay(db, key, digest)
        if previous:
            return previous
        stored = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
        if not stored:
            raise ValueError("稿件已变化，请刷新后重新编辑")
        current = json.loads(stored[0])
        if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != version or fingerprint(current) != body['content_revision']:
            raise ValueError('编辑期间原稿或规则已变化，请刷新')
        from .analysis_publication import check
        check(db, {'kind': 'publish', 'content': value, 'human_review': True}, policy)
        if not publication_sources.current(db, value, {'source_signatures': signatures}, policy):
            raise ValueError('编辑期间来源已变化，请刷新后核对')
        release = load(db, identity)
        if body.get('expected_release_revision') is not None and (release or {}).get('revision', 0) != body['expected_release_revision']:
            raise ValueError('原排期已变化，请刷新后编辑')
        if revisions is not None:
            creative_preview.confirm(store, db, parent, policy, body, value, revisions, release)
        if body.get('designer_job_id'):
            from .designer_apply import verified
            from .designer_jobs import read
            job = read(db, body['designer_job_id'])
            verified(store, db, job)
            if job['kind'] != 'content' or job['origin_id'] != identity or value['asset_ids'][:1] != [job['asset_id']]:
                raise ValueError('封面不属于当前稿件')
            value['cover_origin'] = 'user_selected' if job['mode'] == 'upload' else 'designer'
        from .creative_cards import assess_edit
        assess_edit(store, db, policy, value)
        from .content_edits import write
        write(db, identity, current, value, feedback_version=body.get("feedback_version"))
        from .folder_files import queue, flush
        pending = queue(store, db, 'content', identity, value)
        result = {'id': identity, 'updated_in_place': True, 'original_schedule_retained': False,
                  'detail': '已更新原内容，原审核与排期已失效；请重新审核后安排发布'}
        if body.get('designer_job_id'):
            from .designer_jobs import save
            job['applied'] = result
            save(db, job)
        db.execute("INSERT INTO objects VALUES (?,'content_version_request',?,?)", (key, encoded({'digest': digest, 'result': result}), now_iso()))
    if pending:
        flush(store, 'content', identity)
    return result


def _prepare_edit(store, parent, body, policy, version):
    from .draft_feedback import check_text_edit

    changes, revisions = body, None
    with store.connection() as db:
        db.execute("BEGIN")
        if "preview_edit" in body:
            changes, revisions = creative_preview.prepare(store, db, parent, policy, body)
        check_text_edit(db, parent["id"], parent, changes, body.get("feedback_version"))
    if revisions is None:
        return edited_manuscript(store, parent, body, policy, version), None
    value = proposed(store, parent, changes, policy, version, design_cover=False)
    if "asset_ids" not in changes:
        for key in ("cover_origin", "designer_applied_title", "designer_background_job", "visual_required", "visual_set_id"):
            if key in parent:
                value[key] = parent[key]
    return value, revisions


def edited_manuscript(store, parent, body, policy, version):
    from .writing_document import project, validate as validate_document, SCHEMA_VERSION
    if 'editor_document' in body:
        if not parent.get('editor_document') or 'body' in body or 'asset_ids' in body:
            raise ValueError('富文本修改应使用原稿文档')
        document = validate_document(body['editor_document'])
        update = project(document)
        if update['pending_images'] or not update['body'].strip():
            raise ValueError('请填写正文并完成图片上传')
        images = parent.get('asset_ids', [])
        embedded = set(project(parent['editor_document'])['asset_ids'])
        retained = [asset for index, asset in enumerate(images) if index == 0 or asset not in embedded]
        assets = list(dict.fromkeys(retained + update['asset_ids']))
        value = proposed(store, parent, {**body, 'body': update['body'], 'asset_ids': assets}, policy, version)
        return {**value, 'editor_document': document, 'editor_document_version': SCHEMA_VERSION}
    if parent.get('editor_document'):
        if body.get('body', parent['body']) != parent['body']:
            raise ValueError('富文本稿件请在独立写稿页编辑')
        if not set(project(parent['editor_document'])['asset_ids']).issubset(body.get('asset_ids', parent['asset_ids'])):
            raise ValueError('正文中的图片请在独立写稿页删除')
    return proposed(store, parent, body, policy, version)

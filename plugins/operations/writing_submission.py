"""Commit a working draft to its original manuscript; never approve, schedule or publish it."""
import hashlib
import json
import uuid

from . import writing_drafts as drafts, writing_origin
from .writing_document import project
from .content_release import fingerprint, validate
from . import publication_sources
from .policy import now_iso, local_day
from .store import encoded


def candidate(data):
    projection = project(data['document'], data['cover_asset_id'])
    content = {'title': data['title'], 'body': projection['body'], 'asset_ids': projection['asset_ids'], 'source_ids': data['source_ids']}
    if data['origin']['kind'] == 'original' and data['original']:
        content['authorship'] = {'kind': 'human_original', 'declared': True, 'draft_id': data['id']}
    return content, projection


def _preview_sources(store, db, content, parent, required):
    from .policy import stored_policy
    policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
    signatures = publication_sources.snapshot(db, policy, content, parent=parent)
    if required:
        versions = parent.get("organization_ids")
        if versions and any(signatures[key] not in versions for key in required):
            raise ValueError(publication_sources.CHANGED)
    if (parent.get("selected_topic") or {}).get("creative_brief"):
        from .creative_cards import check_release
        proposed = dict(content, selected_topic=parent["selected_topic"])
        publication_sources.bind(proposed, parent, signatures)
        check_release(store, db, policy, proposed)


def preview(store, data):
    from .content import validate_content
    content, projection = candidate(data)
    issues = []
    if data['archived']:
        issues.append('草稿已归档，请另存副本')
    if projection['pending_images']:
        issues.append('有图片未上传或未导入，请完成上传或移除占位')
    if len(content['asset_ids']) > 18:
        issues.append('当前发布通道最多使用 18 张图片')
    with store.connection() as db:
        db.execute("BEGIN")
        try:
            content["source_ids"], required = writing_origin.source_selection(db, data)
            parent = writing_origin.source_evidence(db, data)
        except ValueError as exc:
            # Older copies without a recoverable parent must remain readable.
            issues.append(str(exc))
            required, parent = [], {}
        sources = [dict(row) for row in db.execute("SELECT id FROM objects WHERE kind='source' AND id IN (SELECT value FROM json_each(?))", (encoded(content['source_ids']),))]
        missing = set(content['source_ids']) - {row['id'] for row in sources}
        if missing:
            from .retained_citations import covered
            preserved = missing.intersection(covered(db, parent))
            sources.extend({"id": key} for key in preserved)
            missing.difference_update(preserved)
        if not missing and content["source_ids"]:
            try:
                _preview_sources(store, db, content, parent, required)
            except ValueError as exc:
                issues.append(str(exc))
        assets = [dict(row) for row in db.execute("SELECT id FROM objects WHERE kind='asset' AND json_extract(data,'$.authorized')=1 "
                    "AND COALESCE(json_extract(data,'$.revoked'),0)=0 AND id IN (SELECT value FROM json_each(?))", (encoded(content['asset_ids']),))]
    if missing.intersection(required):
        issues.append('原稿来源已不可用，请在回收站恢复后重新核对')
    if missing.difference(required):
        issues.append('所选来源已不可用，请在「原创与来源」移除失效引用或恢复资料')
    if not missing:
        try:
            validate_content(content, sources, assets)
        except ValueError as exc:
            issues.append(str(exc))
    if not content['source_ids'] and not (data['origin']['kind'] == 'original' and data['original']):
        issues.append('请选择引用来源；全新手稿也可明确声明原创')
    return {**projection, 'title': content['title'], 'title_characters': len(content['title']), 'revision': data['revision'],
            'issues': list(dict.fromkeys(issues)), 'limits': {'title': 20, 'body': 900, 'images': 18},
            'automatic_cover': not content['asset_ids'], 'can_submit': not issues}


def build(store, data, version, policy):
    from .content_versions import proposed
    from .content_cover import with_candidate
    content, _ = candidate(data)
    content = with_candidate(store, content, data, kind='writing')
    origin = data['origin']
    if origin.get('content_id'):
        from .content_release import manuscript
        parent = manuscript(store, origin['content_id'])
        if fingerprint(parent) != origin['content_revision']:
            raise drafts.DraftConflict('提交期间原文章已变化，请重新选择提交方式')
    else:
        parent = data.get('source_evidence')
    if parent:
        if origin['kind'] == 'derived':
            content['source_ids'] = list(dict.fromkeys(parent.get('source_ids', []) + content['source_ids']))
        content = proposed(store, {**parent, 'id': origin.get('content_id')}, content, policy, version, design_cover=False)
        if parent.get('require_operator_release'):
            content['require_operator_release'] = True
        if not origin.get('content_id'):
            content.pop('parent_content_id', None)
            content.pop('revision_root_id', None)
    else:
        content.update(manual=True, day=local_day(policy), version=version, scope_topic=policy['topic'], created=now_iso(),
                       ready=bool(content['asset_ids']), state='pending_review' if content['asset_ids'] else 'needs_material', quality={'pass': None, 'reason': '手写稿件，等待人工审核'})
    if data['origin']['kind'] == 'original' and not data['original']:
        content.pop('authorship', None)
    if data.get('kanban_target'):
        content['kanban_target'] = data['kanban_target']
    if data.get('folder_revision') or data.get('assistant_authored'):
        content['require_operator_release']=True
    content.update(editor_document=data['document'], editor_document_version=data['document_version'], writing_draft_id=data['id'])
    return content


def submit(store, identity, body, *, kanban_handoff=False):
    request_key, digest = drafts.request(body, 'submit', identity)
    with store.connection() as db:
        previous = drafts.replay(db, request_key, digest)
        if previous:
            return previous
        data = drafts.read(db, identity)
    drafts.check_revision(data, body)
    version, policy = store.policy()
    if body.get('version') != version:
        raise drafts.DraftConflict('运营规则已变化，请刷新发布预览')
    checked = preview(store, data)
    if checked['issues']:
        raise ValueError('；'.join(checked['issues']))
    signature = hashlib.sha256(encoded({'draft': data['input_digest'], 'policy': version}).encode()).hexdigest()
    last = data.get('last_submission')
    with store.connection() as db:
        if last and last.get('revision') == data['revision'] and last.get('signature') == signature:
            db.execute('BEGIN IMMEDIATE')
            drafts.check_revision(drafts.read(db, identity), body)
            previous = drafts.replay(db, request_key, digest)
            return previous or drafts.remember(db, request_key, digest, last)
        db.execute('BEGIN')
        writing_origin.prepare(db, data, body, proposed=checked)
    content = build(store, data, version, policy)
    from .writing_integrity import asset_revisions, confirm_assets
    with store.connection() as db:
        asset_signatures = asset_revisions(db, content['asset_ids'])
    source_signatures = validate(store, content, require_assets=False)
    if source_signatures and not content.get("organization_ids"):
        publication_sources.bind(content, {}, source_signatures)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = drafts.replay(db, request_key, digest)
        if previous:
            return previous
        current = drafts.read(db, identity)
        drafts.check_revision(current, body)
        previous_submission = current.get('last_submission') or {}
        if (previous_submission.get('revision') == current['revision'] and previous_submission.get('signature') == signature
                and previous_submission.get('content_revision') == current['origin'].get('content_revision')):
            return drafts.remember(db, request_key, digest, current['last_submission'])
        if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != version:
            raise drafts.DraftConflict('提交期间规则已变化，请刷新')
        confirm_assets(db, content['asset_ids'], asset_signatures)
        from .creative_cards import check_release
        check_release(store, db, policy, content)
        from .analysis_publication import check
        check(db, {'kind': 'publish', 'content': content, 'human_review': True}, policy)
        if not publication_sources.current(db, content, {'source_signatures': source_signatures}, policy):
            raise ValueError('提交期间来源已变化，请重新核对')
        origin = data['origin']
        if origin.get('content_id'):
            parent = db.execute("SELECT data FROM objects WHERE id=? AND kind='content'", (origin['content_id'],)).fetchone()
            if not parent or fingerprint(json.loads(parent[0])) != origin['content_revision']:
                raise drafts.DraftConflict('原稿已变化，请重新核对')
        content_id = origin.get('content_id')
        updated = bool(content_id)
        if content_id:
            from .content_edits import write
            write(db, content_id, json.loads(parent[0]), content, feedback_version=body.get("feedback_version"))
        else:
            if kanban_handoff and current.get("kanban_target") and current["revision"] == 1:
                from .kanban_review import apply_policy
                apply_policy(db, content)
            content_id = uuid.uuid4().hex
            db.execute("INSERT INTO objects VALUES (?,'content',?,?)", (content_id, encoded(content), now_iso()))
            from .daily_tasks import record_draft
            record_draft(store, db, {**content,'id':content_id})
        result = {'id': identity, 'revision': current['revision'], 'content_id': content_id, 'signature': signature,
                  'content_revision': fingerprint(content), 'revision_root_id': content.get('revision_root_id') or content_id,
                  'updated_in_place': updated, 'detail': '已保存到原内容；请重新审核后安排发布' if updated else '已创建待审核内容；尚未授权发布', 'at': now_iso()}
        current['origin'] = {**origin, 'content_id': content_id, 'content_revision': fingerprint(content), 'title': content['title']}
        current['source_evidence'] = writing_origin.evidence(content)
        current['last_submission'] = result
        current['updated'] = result['at']
        drafts.store_draft(db, current)
        from .folder_files import queue, flush
        pending = queue(store, db, 'content', content_id, content)
        drafts.remember(db, request_key, digest, result)
    if pending:
        flush(store, 'content', content_id)
    return result

"""Keep the source evidence of a draft separate from its submission destination."""
import json

from .content_release import fingerprint
from .writing_document import from_plain, SCHEMA_VERSION


def original(content):
    value = content.get('authorship', {})
    return value.get('kind') == 'human_original' and value.get('declared') is True


def evidence(content):
    # Only the fields needed by content_versions.proposed, never the original body.
    keys = ('source_ids', 'organization_ids', 'organized_evidence', 'analysis_context',
            'selected_topic', 'day', 'authorship', 'require_operator_release')
    return {key: content[key] for key in keys if key in content}


def _version(db, identity, revision=None):
    row = db.execute("SELECT kind,data FROM objects WHERE id=? AND kind IN ('content','recycled_content')",
                     (identity,)).fetchone()
    if not row or (not revision and row[0] != 'content'):
        return None
    current = json.loads(row[1])
    if not revision or fingerprint(current) == revision:
        return current
    for item in db.execute("SELECT data FROM objects WHERE kind='content_edit_history' "
                           "AND json_extract(data,'$.content_id')=?", (identity,)):
        previous = json.loads(item[0])['content']
        if fingerprint(previous) == revision:
            return previous
    return None


def source_evidence(db, data):
    if 'source_evidence' in data:
        return data['source_evidence']
    origin = data['origin']
    if not origin.get('content_id'):
        return {}
    # Older copies only recorded the fingerprint. Their source may now be in the bin.
    parent = _version(db, origin['content_id'], origin.get('content_revision'))
    if parent is None:
        parent = _version(db, origin['content_id'])
    if parent is None and origin['kind'] == 'derived':
        raise ValueError('缺少原稿的来源依据，请先恢复原作品并核对来源')
    return evidence(parent or {})


def required_sources(db, data):
    if data["origin"]["kind"] != "derived":
        return []
    return source_evidence(db, data).get("source_ids", [])


def source_selection(db, data):
    required = required_sources(db, data)
    return list(dict.fromkeys([*required, *data["source_ids"]])), required


def initial(db, body):
    from .writing_drafts import read, fields
    if body.get('copy_from'):
        source = read(db, body['copy_from'])
        value = fields(body['local']) if body.get('local') else fields(source)
        if source['origin']['kind'] == 'derived' and value['original']:
            raise ValueError('派生稿件不能移除原稿依据')
        return {**value, 'origin': source['origin'], 'copied_from': source['id'],
                'source_evidence': source_evidence(db, source)}
    if body.get('from_content'):
        content = _version(db, body['from_content'], body.get('from_revision'))
        if not content:
            raise ValueError('原稿版本不可用，请重新打开文章')
        return {'title': content['title'], 'document': content.get('editor_document') or from_plain(content['body'], content.get('asset_ids', [])),
                'document_version': SCHEMA_VERSION, 'cover_asset_id': (content.get('asset_ids') or [''])[0],
                'source_ids': content.get('source_ids', []), 'original': original(content),
                'source_evidence': evidence(content),
                'origin': {'kind': 'original' if original(content) else 'derived', 'content_id': body['from_content'],
                           'title': content['title'], 'content_revision': fingerprint(content)}}
    return {'title': '', 'document': from_plain(''), 'document_version': SCHEMA_VERSION, 'cover_asset_id': '',
            'source_ids': [], 'original': False, 'origin': {'kind': 'original'}}


def target(db, draft):
    origin = draft['origin']
    last = draft.get('last_submission') or {}
    identity = last.get('content_id') or origin.get('content_id')
    if not identity or (not last and (draft.get('copied_from') or draft.get('folder_revision'))):
        return {'state': 'new'}
    parent = _version(db, identity)
    if parent is None:
        return {'state': 'missing'}
    revision = fingerprint(parent)
    expected = last.get('content_revision') or origin.get('content_revision')
    changed = revision != expected if expected else bool(parent.get('edit_revision'))
    return {'state': 'changed' if changed else 'current', 'revision': revision,
            'title': parent['title'], 'id': identity}


def prepare(db, data, body, *, proposed):
    from .draft_feedback import submission_choices
    from .writing_drafts import DraftConflict
    destination = target(db, data)
    mode = body.get('mode')
    if mode not in (None, 'new', 'update'):
        raise ValueError('提交方式无效')
    # An explicit update can point at a newer parent with different citations.
    # Retain the evidence of the version this draft was actually based on too.
    data["source_ids"], _ = source_selection(db, data)
    if mode == 'new' or destination['state'] == 'new':
        if mode == 'update':
            raise DraftConflict('此草稿只能作为新文章提交')
        data['source_evidence'] = source_evidence(db, data)
        data['origin'] = {'kind': data['origin']['kind']}
        return
    if destination['state'] == 'missing':
        raise DraftConflict('原文章已删除，草稿已保留，请作为新文章提交')
    if (mode == 'update' and body.get('target_revision') != destination['revision']
            or mode is None and destination['state'] == 'changed'):
        raise DraftConflict('原文章已变化，草稿已保留，请重新选择提交方式')
    submission_choices(db, destination, proposed)
    feedback = destination.get('feedback')
    if feedback and (mode != 'update' or feedback['version'] != body.get('feedback_version')):
        raise DraftConflict('原稿有新的手机修改建议，草稿已保留，请重新提交并核对建议')
    data['origin'] = {**data['origin'], 'content_id': destination['id'], 'content_revision': destination['revision']}

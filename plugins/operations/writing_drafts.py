"""Mutable, scoped writing copies; autosave never creates a publishable manuscript."""
import hashlib
import json
import re
import uuid

from .store import encoded
from .policy import now_iso
from .writing_document import validate, SCHEMA_VERSION


class DraftConflict(ValueError):
    pass


def key(identity):
    if not isinstance(identity, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', identity):
        raise ValueError('草稿标识无效')
    return 'writing-draft:' + identity


def read(db, identity):
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='writing_draft'", (key(identity),)).fetchone()
    if not row:
        raise KeyError('写作草稿不存在')
    return json.loads(row[0])


def request(body, operation, identity):
    value = body.get('request_id')
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', value):
        raise ValueError('请求标识无效')
    digest = hashlib.sha256(encoded({'operation': operation, 'id': identity, 'body': body}).encode()).hexdigest()
    return 'writing-request:' + value, digest


def replay(db, request_key, digest):
    row = db.execute("SELECT data FROM objects WHERE id=? AND kind='writing_request'", (request_key,)).fetchone()
    if not row:
        return None
    data = json.loads(row[0])
    if data['digest'] != digest:
        raise DraftConflict('同一请求标识不能用于不同修改')
    return data['result']


def remember(db, request_key, digest, result):
    db.execute("INSERT INTO objects VALUES (?,'writing_request',?,?)", (request_key, encoded({'digest': digest, 'result': result}), now_iso()))
    return result


def fields(body):
    allowed = {'title', 'document', 'document_version', 'source_ids', 'original', 'cover_asset_id'}
    value = {name: body[name] for name in allowed if name in body}
    if not isinstance(value.get('title'), str) or len(value['title']) > 200:
        raise ValueError('草稿标题最多 200 字')
    if value.get('document_version') != SCHEMA_VERSION:
        raise ValueError('文档版本不受支持，请更新客户端')
    value['document'] = validate(value.get('document'))
    source_ids = value.get('source_ids', [])
    if not isinstance(source_ids, list) or len(source_ids) > 200 or any(not isinstance(v, str) or not 0 < len(v) <= 160 for v in source_ids):
        raise ValueError('引用来源格式无效')
    if type(value.get('original', False)) is not bool or not isinstance(value.get('cover_asset_id', ''), str):
        raise ValueError('草稿声明或封面格式无效')
    if len(value.get('cover_asset_id', '')) > 160:
        raise ValueError('封面标识无效')
    value.update(source_ids=list(dict.fromkeys(source_ids)), original=value.get('original', False), cover_asset_id=value.get('cover_asset_id', ''))
    return value


def has_content(value):
    def meaningful(node):
        if node.get('type') == 'image' and node.get('attrs', {}).get('assetId'):
            return True
        return bool(node.get('text', '').strip()) or any(map(meaningful, node.get('content', [])))
    return bool(value['title'].strip() or value.get('cover_asset_id') or meaningful(value['document']))


def input_digest(data):
    return hashlib.sha256(encoded({name: data[name] for name in ('title', 'document', 'document_version', 'source_ids', 'original', 'cover_asset_id')}).encode()).hexdigest()


def check_revision(data, body):
    if data.get('archived'):
        raise DraftConflict('草稿已归档，可另存副本继续编写')
    if type(body.get('expected_revision')) is not int or body['expected_revision'] != data['revision']:
        raise DraftConflict('草稿已在其他窗口更新；请另存副本或重新载入服务器版本')


def store_draft(db, data):
    # Number only real edits, including first saves made after the original changed.
    if (data.get('origin_input_digest') and not data.get('edit_number')
            and data['input_digest'] != data['origin_input_digest'] and not data.get('last_submission')):
        data['edit_number'] = db.execute(
            "SELECT coalesce(max(json_extract(data,'$.edit_number')),0)+1 FROM objects "
            "WHERE kind IN ('writing_draft','recycled_writing_draft') AND json_extract(data,'$.origin.content_id')=?",
            (data['origin']['content_id'],),
        ).fetchone()[0]
    data['has_content'] = has_content(data)
    db.execute("INSERT INTO objects VALUES (?,'writing_draft',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
               (key(data['id']), encoded(data), data['created']))


def acknowledgment(data):
    return {name: data.get(name) for name in ('id', 'revision', 'updated', 'input_digest', 'last_submission', 'cover_asset_id')}


# A copy or imported file has its own editing history. After its first submission
# it belongs to its own manuscript and can be reopened from that article.
ARTICLE_ID = """COALESCE(json_extract(data,'$.last_submission.content_id'),
    CASE WHEN json_extract(data,'$.copied_from') IS NULL AND NOT COALESCE(json_extract(data,'$.folder_revision'),0)
         THEN json_extract(data,'$.origin.content_id') END)"""


def _copy_guard(store, data):
    # Submission may change the parent and citation evidence without a new
    # editor revision. Bind the reviewed snapshot, not just its revision.
    scope = store.scope or {}
    bound = [scope.get(name) for name in ("business_id", "id", "account")]
    return hashlib.sha256(encoded([bound, data]).encode()).hexdigest()


def create(store, body):
    identity = body.get('id') or uuid.uuid5(uuid.NAMESPACE_URL, str(body.get('request_id'))).hex
    record_key = key(identity)
    receipt, digest = request(body, 'create', identity)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = replay(db, receipt, digest)
        if previous:
            return previous
        if db.execute('SELECT 1 FROM objects WHERE id=?', (record_key,)).fetchone():
            raise DraftConflict('草稿标识已存在，请重新打开或另存副本')
        if "copy_guard" in body and body["copy_guard"] != _copy_guard(store, read(db, body.get("copy_from"))):
            raise DraftConflict("后台草稿已变化，请重新对照两版")
        from .writing_origin import initial
        data = initial(db, body)
        if body.get('from_content') and not body.get('copy_from'):
            data['origin_input_digest'] = input_digest(data)
        if 'first_save' in body:
            if body.get('copy_from') or (body.get('from_content') and not body.get('from_revision')):
                raise ValueError('首次保存必须核对原稿版本')
            if not isinstance(body['first_save'], dict):
                raise ValueError('草稿格式无效')
            value = fields(body['first_save'])
            if data['origin']['kind'] == 'derived' and value['original']:
                raise ValueError('派生稿件不能移除原稿依据')
            if not has_content(value):
                raise ValueError('请填写标题、正文或添加图片后再保存')
            data.update(value)
        stamp = now_iso()
        data.update(id=identity, revision=1, created=stamp, updated=stamp, archived=False)
        data['input_digest'] = input_digest(data)
        store_draft(db, data)
        return remember(db, receipt, digest, {**acknowledgment(data), 'policy_version': db.execute("SELECT version FROM settings WHERE id=1").fetchone()[0]})


def save(store, identity, body):
    receipt, digest = request(body, 'save', identity)
    value = fields(body)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = replay(db, receipt, digest)
        if previous:
            return previous
        data = read(db, identity)
        check_revision(data, body)
        if not has_content(value):
            raise ValueError('请填写标题、正文或添加图片后再保存')
        if body.get('designer_job_id'):
            from .designer_apply import verified
            from .designer_jobs import read as read_job
            job = read_job(db, body['designer_job_id'])
            verified(store, db, job)
            if job['kind'] != 'writing' or job['origin_id'] != identity or job['asset_id'] != value['cover_asset_id']:
                raise ValueError('候选封面不属于当前写作草稿')
        if data['origin']['kind'] == 'derived' and value['original']:
            raise ValueError('派生稿件必须保留原稿依据，不能改为无来源原创')
        if input_digest(value) != data['input_digest']:
            data.update(value, revision=data['revision'] + 1, updated=now_iso(), input_digest=input_digest(value))
            store_draft(db, data)
        return remember(db, receipt, digest, acknowledgment(data))


def archive(store, identity, body):
    receipt, digest = request(body, 'archive', identity)
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = replay(db, receipt, digest)
        if previous:
            return previous
        data = read(db, identity)
        check_revision(data, body)
        data.update(archived=True, revision=data['revision'] + 1, updated=now_iso())
        store_draft(db, data)
        return remember(db, receipt, digest, acknowledgment(data))


def editor_choices(store, draft_id, from_content, from_revision):
    from .draft_feedback import for_editor
    from .content_library import editor_options
    from .writing_origin import initial, source_selection

    with store.connection() as db:
        db.execute("BEGIN")
        if draft_id:
            draft = read(db, draft_id)
        elif from_content:
            draft = initial(db, {"from_content": from_content, "from_revision": from_revision})
        else:
            return editor_options(db, {})
        selected, required = source_selection(db, draft)
        choices = editor_options(db, {"source_ids": selected})
        if draft_id and store.workspace:
            from .writing_images import review
            choices["image_review"] = review(store, db, draft)
        if feedback := for_editor(db, draft):
            choices["phone_feedback"] = feedback
        available = {row["id"] for row in choices["sources"]}
        if set(selected) - available:
            from .retained_citations import covered
            from .writing_origin import source_evidence
            available.update(covered(db, source_evidence(db, draft)))
        return {**choices, "required_source_ids": required,
                "missing_source_ids": [key for key in selected if key not in available]}


def start(store, content_id):
    from .writing_origin import initial
    with store.connection() as db:
        value = initial(db, {'from_content': content_id})
    return {**fields(value), 'origin': value['origin'], 'policy_version': store.policy()[0]}


def listing(store, before=''):
    with store.connection() as db:
        db.create_function('writing_has_content', 1, lambda raw: has_content(json.loads(raw)))
        rows = db.execute(f"""
            WITH drafts AS (
                SELECT id AS storage_id,json_extract(data,'$.id') AS id,json_extract(data,'$.title') AS title,
                       json_extract(data,'$.updated') AS updated,json_extract(data,'$.revision') AS revision,
                       json_extract(data,'$.last_submission.content_id') AS content_id,
                       json_extract(data,'$.last_submission.revision') AS submitted,
                       json_extract(data,'$.origin.title') AS origin_title,
                       json_extract(data,'$.edit_number') AS edit_number,
                       json_extract(data,'$.copied_from') AS copied_from,
                       json_extract(data,'$.input_digest') AS digest,
                       json_extract(data,'$.origin_input_digest') AS baseline,
                       {ARTICLE_ID} AS article_id,json_extract(data,'$.cover_asset_id') AS cover_asset_id
                FROM objects WHERE kind='writing_draft' AND json_extract(data,'$.archived')=0
                AND coalesce(json_extract(data,'$.has_content'),writing_has_content(data))
            )
            SELECT id,title,updated,revision,content_id,article_id,cover_asset_id,origin_title,copied_from,edit_number
            FROM drafts WHERE revision IS NOT submitted
              AND (submitted IS NOT NULL OR article_id IS NULL OR
                   CASE WHEN baseline IS NULL THEN revision > 1 ELSE digest IS NOT baseline END)
              AND (?='' OR updated||storage_id<?)
            ORDER BY updated DESC,storage_id DESC LIMIT 31
        """, (before, before)).fetchall()
    page = [dict(row) for row in rows[:30]]
    return {'items': page, 'next': page[-1]['updated'] + key(page[-1]['id']) if len(rows) > 30 else None}


def detail(store, identity, *, review_changes=False):
    from .draft_feedback import submission_choices
    from .writing_origin import target
    from .writing_submission import candidate, preview
    with store.connection() as db:
        db.execute("BEGIN")
        data = read(db, identity)
        destination = target(db, data)
        if review_changes:
            submission_choices(db, destination, candidate(data)[0])
    checked = preview(store, data)
    guard = _copy_guard(store, data)
    data.pop('source_evidence', None)
    return {**data, 'copy_guard': guard, 'policy_version': store.policy()[0], 'preview': checked,
            'submission_target': destination}

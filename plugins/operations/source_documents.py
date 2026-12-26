"""Keep raw extraction, clean known page chrome, and repair incomplete documents within read budgets."""
import asyncio
import hashlib
import json
import re
import uuid

import httpx

from .collection_ledger import check, check_persisted, release_read, reserve, write
from .collection_validation import canonical_url, document, fingerprint
from .policy import now_iso
from .store import encoded
from .source_image_markup import markup

EXTRACT_LIMIT = 500_000
DOCUMENT_VERSION = 1
FOOTER = '\n──────── [TRUNCATED] ────────'
AUTH_BLOCK = re.compile(r'(?m)^(?:其他扫码方式[^\n]*|下载知乎\s*App|扫码下载知乎\s*App|验证码登录)\s*\n(?:(?!^##? ).*\n){0,60}?关闭二维码\s*(?:\n|$)')


def clean_text(raw):
    body = raw.split(FOOTER, 1)[0]
    def remove(match):
        value = match.group()
        return '' if sum(marker in value for marker in ('验证码登录', '密码登录', '获取短信验证码', '下载知乎', '隐私保护指引')) >= 3 else value
    return AUTH_BLOCK.sub(remove, body).strip()


def prepared(raw, *, truncated=False, original_chars=None):
    text = clean_text(raw)
    incomplete = bool(truncated or FOOTER in raw)
    revision = hashlib.sha256(encoded([text, incomplete]).encode()).hexdigest()
    return {'text': markup(text)[0], 'raw_text': markup(raw)[0], 'document_version': DOCUMENT_VERSION, 'text_revision': revision,
            'truncated': incomplete, 'original_chars': original_chars or len(raw), 'fingerprint': fingerprint(text)}


def requires_repair(source):
    return source.get('truncated', False) or FOOTER in source.get('text', '')


def _allowance(store):
    limit = (store.run_options or {}).get('read_limit')
    if limit is None:
        return float('inf')
    batch = getattr(store, 'debug_id', None) or store.manual_run_id
    used = sum(row.get('attempted', 0) for row in store.objects('collection_run')
               if batch and batch in {row.get('debug_id'), row.get('manual_run_id')})
    return max(0, limit - used)


def _repair_allowed(store, policy, source):
    from .agent_evidence import eligible_source
    from .business_run import active
    from .organization import material_id

    with store.connection() as db:
        db.execute('BEGIN')
        try:
            _, key = eligible_source(db, policy, source['id'], debug_id=getattr(store, 'debug_id', None))
        except ValueError:
            return False
        return key == material_id(policy, source) and active(store, db)


def _fetch_repair(store, policy, day, source, attempt, token):
    from tools.web_tools import web_extract_tool
    from tools.web_result_cache import extract_cache_invalidate
    url = canonical_url(source['url'])
    extract_cache_invalidate(url)
    try:
        data = json.loads(asyncio.run(web_extract_tool([url], char_limit=EXTRACT_LIMIT, include_metadata=True)))
        page = (data.get('results') or [{}])[0]
        raw, error = document(page, data.get('error'))
    except (OSError, ValueError, httpx.HTTPError) as exc:
        raw, error, page = '', str(exc), {}
    check(store, policy)
    store.event('source_repair_attempt', {'day': day, 'source_id': source['id'], 'attempt': attempt,
                                         'error': error, 'complete': bool(raw and not page.get('truncated'))})
    projection = prepared(raw, truncated=page.get('truncated', False), original_chars=page.get('original_chars'))
    if projection['text'] and not projection['truncated']:
        if not _repair_allowed(store, policy, source):
            return None
        from .source_media import capture, image_urls, local_image
        from .collection_ledger import read_heartbeat
        previous = source.get('images', [])
        pending = [i for i in previous if not i.get('id') and i.get('url')]
        found = capture(store, image_urls(page, {'images': pending}, url, raw), url,
                        heartbeat=read_heartbeat(store, policy, url, token))
        images = {i['id']: local_image(i['id']) for i in previous if i.get('id')}
        images.update((i['id'], i) for i in found)
        projection['images'] = list(images.values())
    return projection


def _finish_repair(store, policy, day, source, projection, token):
    from .collection_language import language
    archive = 'source-revision:' + source['id'] + ':' + hashlib.sha256(encoded(source).encode()).hexdigest()
    updated = {**source, **projection, 'summary': '', 'previous_revision': archive, 'repaired_at': now_iso(),
               'document_language': language(projection['text'])}
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        check_persisted(db, policy)
        if token and not release_read(db, policy['topic'], canonical_url(source['url']), token):
            raise ValueError('补读租约已变化，未覆盖来源')
        old = db.execute("SELECT data FROM objects WHERE kind='source' AND id=?", (source['id'],)).fetchone()
        if not old or {**json.loads(old[0]), 'id': source['id']} != source:
            return
        db.execute("INSERT OR IGNORE INTO objects VALUES (?,'source_revision',?,?)",
                   (archive, encoded({**source, 'source_id': source['id'], 'archived_at': now_iso()}), now_iso()))
        write(store, db, 'source', source['id'], updated)
        db.execute('UPDATE collection_urls SET digest=? WHERE topic=ops_topic_key(?) AND source_id=?',
                   (updated['fingerprint'], policy['topic'], source['id']))
        db.execute('INSERT OR IGNORE INTO collection_fingerprints VALUES (ops_topic_key(?),?,?)',
                   (policy['topic'], updated['fingerprint'], source['id']))
    store.event('source_repaired', {'day': day, 'source_id': source['id'], 'revision': projection['text_revision']})


def repair_sources(store, policy, day, sources):
    allowance = _allowance(store)
    for source in sources:
        old_text = source.get('text', '')
        if source.get('folder_file'):
            continue  # A local snapshot can only be updated by explicitly importing the file again.
        needs_fetch = requires_repair(source)
        if not old_text or (not needs_fetch and (source.get('document_version') == DOCUMENT_VERSION or clean_text(old_text) == old_text)):
            continue
        token = None
        if needs_fetch:
            if allowance <= 0 or not _repair_allowed(store, policy, source):
                continue
            token = uuid.uuid4().hex
            url = canonical_url(source['url'])
            attempt = reserve(store, policy, day, url, claim=token)
            if attempt is None:
                continue
            allowance -= 1
        try:
            projection = (_fetch_repair(store, policy, day, source, attempt, token) if needs_fetch else
                          prepared(source.get('raw_text', old_text), original_chars=source.get('original_chars')))
            if projection and not projection['truncated'] and projection['text']:
                _finish_repair(store, policy, day, source, projection, token)
        finally:
            if token:
                with store.connection() as db:
                    release_read(db, policy['topic'], url, token)

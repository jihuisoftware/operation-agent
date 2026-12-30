"""Read public note text under the requesting workflow's authority and shared quotas."""
import hashlib
import uuid

from . import collection_ledger as ledger
from .collection_revisit import save_observation
from .execution.observations import attach
from .execution.xhs_account import account_problem
from .execution.xhs_read import note_link
from .policy import local_day, now_iso
from .source_documents import prepared
from .workspace_execution import check_running


class NoteUnavailable(ValueError):
    """One listing note is unavailable. Other candidates may still be readable."""


def check_target(db, store, target, policy):
    problem = account_problem(db, store.scope['business_id'], target, policy['account_id'])
    if problem:
        raise ValueError(problem)
    if not target['identity']:
        raise ValueError('请先在运营端内嵌窗口确认业务绑定的小红书账号')


def embedded(store, policy, target, *, authorize, inventory, **payload):
    from .workflow import browser
    authorize()
    ledger.check(store, policy)
    check_running(store, web=True)
    if not store.online():
        raise ValueError('桌面执行器离线，请打开该业务的运营端内嵌窗口')
    with store.connection() as db:
        check_target(db, store, target, policy)
    result = browser(store, 'account', {'readonly_inventory': inventory,
                                        'account_id': target['identity'], **payload})
    if result.get('account_id') != target['identity']:
        raise ValueError('网页回执账号与业务绑定账号不一致')
    return result


def _check_save(store, db, policy, target):
    from .business_run import active
    from .execution_pause import guard
    from .web_control import block_reason

    if not active(store, db):
        raise ValueError('业务已切换或暂停，停止采集')
    guard(store, web=True, db=db)
    reason = block_reason(db)
    if reason:
        raise ValueError(reason)
    ledger.check_persisted(db, policy)
    check_target(db, store, target, policy)


def read_note(store, policy, target, value, fallback_url=None, *, authorize, inventory, origin, discovery=None, study_images=""):
    url, navigation = note_link(value)
    day, token = local_day(policy), uuid.uuid4().hex
    authorize()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        _check_save(store, db, policy, target)
        row = db.execute("SELECT o.id,json_extract(o.data,'$.title'),u.source_id,json_extract(o.data,'$.url') "
                         "FROM collection_urls u "
                         "LEFT JOIN objects o ON o.id=u.source_id AND o.kind='source' "
                         "WHERE u.topic=ops_topic_key(?) AND u.url=?", (policy['topic'], url)).fetchone()
        if row and row[0]:
            if note_link(row[3])[0] != url:
                raise ValueError("资料库中的笔记与原帖不匹配")
            attach(db, row[0], url, discovery)
            if not study_images:
                return {'id': row[0], 'title': row[1], 'url': url, 'navigation': navigation, 'existing': True}
    attempt = ledger.reserve(store, policy, day, url, claim=token, expected_source=row[2] if row else None)
    if attempt is None:
        raise ValueError('当日额度、单条重试次数已用完或同一笔记正在采集')
    try:
        page = embedded(store, policy, target, authorize=authorize, inventory=inventory, operation='read', url=navigation,
                        **({'study_images': study_images} if study_images else {}),
                        **({'fallback_url': fallback_url} if fallback_url else {}))
        if page.get('state') == 'unavailable':
            raise NoteUnavailable(str(page.get('reason') or '这篇小红书笔记当前不可访问（300031）'))
        if note_link(page.get('url'))[0] != url or not isinstance(page.get('text'), str) or not page['text'].strip():
            raise ValueError('未在指定笔记取得可保存的正文')
        title = str(page.get('title') or page['text'].splitlines()[0])[:240]
        document = prepared(page['text'])
        pictures = {"peer_images": page.get("peer_images", [])} if study_images else {}
        if row and row[0]:
            with store.connection() as db:
                old = db.execute("SELECT data FROM objects WHERE id=? AND kind='source'", (row[0],)).fetchone()
            import json
            if not old or json.loads(old[0]).get("text") != document["text"] or title != row[1]:
                raise NoteUnavailable("原帖内容已变化，请先更新来源")
            return {"id": row[0], "title": title, "url": url, "existing": True, **pictures}
        identity = hashlib.sha256(f'{day}:{url}'.encode()).hexdigest()
        record = {**document, 'day': day, 'scope_topic': policy['topic'], 'url': url, 'title': title,
                  'collected_at': now_iso(), 'state': 'read', 'summary': '', 'attempts': attempt,
                  'origins': [{**origin, 'seen': day}], 'images': [], 'read_outcome': 'new'}
        authorize()
        check_running(store, web=True)
        with store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            _check_save(store, db, policy, target)
            if not ledger.release_read(db, policy['topic'], url, token):
                raise ValueError('采集读取租约已变化')
            duplicate = db.execute('SELECT source_id FROM collection_fingerprints WHERE topic=ops_topic_key(?) AND digest=?',
                                   (policy['topic'], document['fingerprint'])).fetchone()
            record.update(is_new=not duplicate, previous_source_id=duplicate[0] if duplicate else None)
            identity=ledger.source_key(db,identity)
            ledger.write(store, db, 'source', identity, record)
            save_observation(db, record, identity, 0)
            attach(db, identity, url, discovery, page.get('_collection'))
            store.write_event(db, 'source_attempt', {'day': day, 'scope_topic': policy['topic'], 'url': url,
                              'attempt': attempt, 'state': 'read', 'source_id': identity, 'duplicate_of': record['previous_source_id']})
        return {'id': identity, 'url': url, 'title': title, 'navigation': navigation, 'existing': False, **pictures}
    finally:
        with store.connection() as db:
            ledger.release_read(db, policy['topic'], url, token)

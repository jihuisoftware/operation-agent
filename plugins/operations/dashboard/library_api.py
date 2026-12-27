"""Bounded page projections with independent cursors and explicit owning Profile."""
import json
from fastapi import APIRouter, HTTPException
from plugins.operations.store import Store

router = APIRouter()
# Cover Studio and the publisher resolve generated artwork by ID, independently of this list.
LIBRARY_ASSETS = "kind='asset' AND COALESCE(json_extract(data, '$.revoked'), 0)=0"
PRIMARY = {'assets': ('objects', LIBRARY_ASSETS), 'content': ('objects', "kind='content'"),
           'interactions': ('actions', "kind!='publish'"), 'reports': ('objects', "kind='report'"),
           'history': ('runs', '1=1')}


def objects(db, kind, identities=None):
    if identities is None:
        rows = db.execute('SELECT * FROM objects WHERE kind=? ORDER BY rowid DESC LIMIT 100', (kind,))
    else:
        rows = db.execute('SELECT * FROM objects WHERE kind=? AND id IN (SELECT value FROM json_each(?))', (kind, json.dumps(identities)))
    return [{**json.loads(r['data']), 'id': r['id'], 'created': r['created']} for r in rows]


def content_data(db, rows):
    content = [{**json.loads(r['data']), 'id': r['id'], 'created': r['created']} for r in rows]
    for item in content:
        from plugins.operations.content_edits import latest_action
        action = latest_action(db, item['id'], item)
        item['publication_state'] = action['state'] if action else None
        from plugins.operations.content_release import load, fingerprint
        item['release'] = load(db, item['id'])
        item['content_revision'] = fingerprint(item)
        item['policy_version'] = db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0]
    from ..asset_consent import annotate as annotate_consent
    annotate_consent(db, content)
    from ..publication_sources import annotate as annotate_sources
    annotate_sources(db, content)
    from plugins.operations.publication_waiting import annotate
    annotate(db, content)
    sources = {s['id']: s for s in objects(db, 'source')}
    sources.update({s['id']: s for s in objects(db, 'source', [identity for item in content for identity in item.get('source_ids', [])])})
    return {'content': content, 'asset': objects(db, 'asset'), 'source': list(sources.values())}


def _assets(category):
    cover = "COALESCE(json_extract(data,'$.generated_typography'),0) OR COALESCE(json_extract(data,'$.designer_cover'),0)"
    return LIBRARY_ASSETS + f" AND ({cover})=" + ('1' if category == 'covers' else '0')


def _phone_export(store, section, record, category, before):
    from ..asset_consent import phone_export_binding
    from .request_errors import checked

    if section != 'assets' or not record or before:
        raise HTTPException(400, '请指定一张已授权的素材')
    with store.connection() as db:
        db.execute('BEGIN')
        row = db.execute(f"SELECT data FROM objects WHERE id=? AND {_assets(category)}", (record,)).fetchone()
        if not row:
            raise HTTPException(400, '素材不存在或已撤回')
        binding = checked(lambda: phone_export_binding(store, db, record))
        asset = json.loads(row[0])
        fields = ("name", "sha256", "authorized", "revoked", "business_id", "topic_id", "consent_revision")
        return {"asset": [{"id": record, **{key: asset[key] for key in fields if key in asset}}],
                "phone_export": binding}


@router.get('/library/{section}')
def library(section: str, before: int = 0, filter: str = '', record: str = '', compact: bool = False,
            status: str = 'all', phone_export: bool = False):
    filters = {'', 'covers'} if section == 'assets' else {'', 'published', 'pending', 'drafts', 'comment', 'reply', 'dm', 'follow'}
    if section == 'content':
        filters.add('needs_work')
    if section not in PRIMARY or before < 0 or filter not in filters:
        raise HTTPException(400, '资料筛选条件无效')
    store = Store()
    if phone_export:
        return _phone_export(store, section, record, filter, before)
    if section == 'content':
        from ..content_library import listing
        try:
            return listing(store, before, filter, record, status, compact)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    table, condition = PRIMARY[section]
    if section == 'assets':
        condition = _assets(filter)
    params = []
    if section == 'interactions' and filter in ('comment', 'follow', 'reply', 'dm'):
        condition += ' AND kind=?'
        params.append(filter)
    with store.connection() as db:
        result = db.execute(f"SELECT rowid AS cursor,* FROM {table} WHERE {condition} AND (?='' OR id=?) AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT 101", (*params, record, record, before, before))
        rows = result.fetchmany(100)
        data = {'actions': [], 'next': str(rows[-1]['cursor']) if result.fetchone() is not None else None}
        if table == 'actions':
            from ..execution.action_revisions import present
            data['actions'] = [present(store, r) for r in rows if not filter or filter == 'published' or r['kind'] == filter]
        elif section == 'content':
            data.update(content_data(db, rows))
        elif table == 'objects':
            kind = 'asset' if section == 'assets' else 'report'
            data[kind] = [{**json.loads(r['data']), 'id': r['id'], 'created': r['created']} for r in rows]
            if kind=='report':
                from ..daily_receipts import markdown
                for report in data[kind]:
                    report['markdown'] = markdown(db, report, report['markdown'])
        else:
            data['runs'] = [dict(r) for r in rows]
            if store.scope:
                data["receipt_scope"] = {"business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
            data['task'] = objects(db, 'task')
        if section == 'interactions':
            from ..execution import layout_holds

            inbox = db.execute("SELECT * FROM objects WHERE kind='inbox' AND json_extract(data,'$.kind')=? ORDER BY rowid DESC LIMIT 100", (filter,))
            data.update(inbox=[{**json.loads(r['data']), 'id': r['id']} for r in inbox],
                        block=[b for b in objects(db, 'block') if b.get("error_code") not in layout_holds.DRIFT.values()])
            if filter == 'comment':
                data['layout_review'] = layout_holds.summary(db, 'comment')
    return data


@router.get('/reports/reader')
def read_report(day: str = '', record: str = ''):
    from plugins.operations.report_reader import reader
    try:
        return reader(Store(), day=day, record=record)
    except KeyError as exc:
        raise HTTPException(404, '当前主题没有这份日报') from exc


@router.post('/reports/retry')
def retry_report(body: dict):
    from ..daily_close import request
    from .request_errors import checked
    return checked(lambda: request(Store(), body))


@router.get('/reports/{identity}/details')
def report_details(identity: str):
    store = Store()
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='report' AND id=?", (identity,)).fetchone()
        if not row:
            raise HTTPException(404, '日报不存在')
        record = json.loads(row['data'])
        details = db.execute("SELECT data FROM objects WHERE kind='report_detail' AND id=?", (record.get('details_id', ''),)).fetchone()
        from ..daily_receipts import markdown
        return {'id': identity, 'markdown': markdown(db,record,json.loads(details['data'])['markdown'] if details else record['markdown'])}

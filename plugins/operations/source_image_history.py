"""Convert historical image attachments using the same private image store as collection."""
import json

from .organization import material_id
from .source_image_markup import markup
from .source_media import directory, fetch_image, image_urls, local_image
from .store import encoded


def _sources(store):
    with store.connection() as db:
        keys = list(db.execute("SELECT id,kind FROM objects WHERE kind IN ('source','source_revision') ORDER BY rowid"))
    for identity, kind in keys:
        with store.connection() as db:
            row = db.execute('SELECT data FROM objects WHERE id=? AND kind=?', (identity, kind)).fetchone()
        if row:
            yield identity, kind, row[0]


def _known_images(store):
    path = directory(store)
    existing = {r['id'] for r in store.objects('source_image') if (path / r['file']).is_file()}
    known = {}
    for _, _, raw in _sources(store):
        for image in json.loads(raw).get('images', []):
            if image.get('url') and image.get('id') in existing:
                known[image['url']] = (image['id'], None)
    return existing, known


def localize(store, resolve=None):
    resolve = resolve or (lambda url: fetch_image(store, url))
    existing, known = _known_images(store)
    updated = saved = failed = 0
    for identity, kind, raw in _sources(store):
        source = json.loads(raw)
        previous = source.get('images', [])
        attached = {i['url']: i['id'] for i in previous if i.get('url') and i.get('id') in existing}
        images = {i['id']: local_image(i['id']) for i in previous if i.get('id') and not i.get('url')}
        errors = []
        urls = image_urls({'images': previous}, {}, source.get('url', ''), source.get('raw_text') or source.get('text', ''))
        for url in urls:
            if url in attached:
                identity_here = attached[url]
                images[identity_here] = local_image(identity_here)
                continue
            if url not in known:
                known[url] = resolve(url)
            image_id, error = known[url]
            if image_id:
                images[image_id] = local_image(image_id)
                existing.add(image_id)
            else:
                errors.append(error)
        result = dict(source)
        if previous or images:
            result['images'] = list(images.values())
        for key in ('text', 'raw_text'):
            if source.get(key):
                result[key] = markup(source[key])[0]
        if result == source:
            continue
        if kind == 'source' and result.get('text') != source.get('text'):
            policy = {'topic': source.get('scope_topic', '')}
            result['image_migration_signature'] = {
                'original': material_id(policy, {**source, 'id': identity}),
                'localized': material_id(policy, {**result, 'id': identity})}
        with store.connection() as db:
            changed = db.execute('UPDATE objects SET data=? WHERE id=? AND data=?', (encoded(result), identity, raw))
            if not changed.rowcount:
                raise ValueError('资料在补图期间已更新，请重新执行补图')
            for error in errors:
                store.write_event(db, 'source_image_error', {'source_id': identity, 'source_url': source.get('url'),
                                                             'error': error, 'historical': True})
        updated += 1
        saved += len(images)
        failed += len(errors)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_remove(data,'$.url') WHERE kind='source_image' "
                   "AND json_type(data,'$.url') IS NOT NULL")
    return {'updated': updated, 'local_references': saved, 'failed_references': failed}

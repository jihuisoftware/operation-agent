"""Old topic indexes retain revisit state and accept both collection write paths."""
import json
import sqlite3

import pytest

from plugins.operations.collection_revisit import save_observation, snapshot
from plugins.operations.store import Store


@pytest.mark.parametrize("existing_author", [False, True], ids=['nine-columns', 'partial-upgrade'])
def test_open_old_index_and_resume_collection(tmp_path, existing_author):
    path = tmp_path / 'topic.db'
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE collection_urls (
            topic TEXT NOT NULL, url TEXT NOT NULL, last_day TEXT NOT NULL, next_day TEXT NOT NULL,
            digest TEXT NOT NULL, unchanged INTEGER NOT NULL, source_id TEXT NOT NULL, feed_updated TEXT,
            origins TEXT NOT NULL, PRIMARY KEY(topic,url))""")
        db.execute("INSERT INTO collection_urls VALUES (?,?,?,?,?,?,?,?,?)",
                   ('新闻', 'https://example.org/old', '2026-11-20', '2026-12-04', 'old-hash', 3, 'old', None, '[]'))
        if existing_author:
            db.execute('ALTER TABLE collection_urls ADD COLUMN author TEXT')
            db.execute("UPDATE collection_urls SET author='原有署名'")
        db.execute('CREATE TABLE objects(id TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL, created TEXT NOT NULL)')
        for name in ('old', 'bootstrap'):
            source = {'scope_topic': '新闻', 'day': '2026-11-20', 'url': 'https://example.org/' + name,
                      'text': '有效正文', 'title': '旧标题', 'published_at': '2026-11-17', 'author': '资料署名'}
            db.execute("INSERT INTO objects VALUES (?, 'source', ?, '2026-11-20')", (name, json.dumps(source)))

    store = Store(path)
    history, _, _ = snapshot(store, '新闻', '2026-11-26')
    old = history['https://example.org/old']
    assert (old['digest'], old['unchanged'], old['next_day']) == ('old-hash', 3, '2026-12-04')
    assert old['title'] == '旧标题' and old['author'] == ('原有署名' if existing_author else '资料署名')
    assert history['https://example.org/bootstrap']['published_at'] == '2026-11-17'

    record = {**source, 'url': old['url'], 'day': '2026-11-26', 'fingerprint': 'new-hash',
              'origins': [], 'title': '新版', 'author': '新署名', 'published_at': '2026-11-25'}
    with store.connection() as db:
        save_observation(db, record, 'new', 0)
    history, _, _ = snapshot(Store(path), '新闻', '2026-11-26')
    updated = history[old['url']]
    assert (updated['source_id'], updated['title'], updated['author'], updated['published_at']) == (
        'new', '新版', '新署名', '2026-11-25')


def test_reopen_removes_empty_failures_and_preserves_individual_attempts(tmp_path):
    store = Store(tmp_path / 'legacy.db')
    day = '2026-11-20'
    failed = {'day': day, 'url': 'https://example.org/a', 'state': 'unavailable', 'text': '', 'attempts': 2}
    store.put('source', failed, 'logged')
    for attempt in (1, 2):
        store.event('source_attempt', {**failed, 'source_id': 'logged', 'attempt': attempt})
    store.put('source', {**failed, 'attempts': 1, 'error': 'timeout', 'url': 'https://example.org/b'}, 'interrupted')
    store.put('source', {**failed, 'state': 'read', 'text': '有效正文'}, 'article')
    for _ in range(2):
        reopened = Store(store.path)
        assert [row['id'] for row in reopened.objects('source')] == ['article']
        with reopened.connection() as db:
            attempts = db.execute("SELECT json_extract(data,'$.source_id'),json_extract(data,'$.attempt'),"
                                  "json_extract(data,'$.error') FROM events WHERE kind='source_attempt' ORDER BY id")
            assert [tuple(row) for row in attempts] == [('logged', 1, None), ('logged', 2, None), ('interrupted', 1, 'timeout')]

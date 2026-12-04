"""Platform publication is a distinct fact from exact approval-image verification."""
import json
from plugins.operations.store import Store
from plugins.operations.overview import overview
from plugins.operations.policy import local_day


def test_published_platform_receipt_counts_even_when_cdn_image_check_is_pending(tmp_path):
    store = Store(tmp_path / 'topic.db')
    day = local_day(store.policy()[1])
    with store.connection() as db:
        for identity, platform, content in [('visible', 'published', 'incomplete'), ('review', 'reviewing', 'matched'), ('unknown', 'unknown', 'matched')]:
            result = {'evidence': '笔记管理核对', 'note_id': identity, 'publication': {'execution': 'verified', 'platform': platform, 'content': content}}
            db.execute('INSERT INTO actions VALUES (?,?,0,?,?,?,?,?,?)', (identity, day, 'publish', identity, 'submitted', json.dumps({'content': {'title': identity}}), json.dumps(result), day + 'T01:00:00+00:00'))
    result = overview(store)
    assert result['counts']['published'] == 1
    assert [row['id'] for row in result['publications']] == ['visible']
    assert result['publications'][0]['content_state'] == 'incomplete'
    with store.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id='visible'").fetchone()[0] == 'submitted'

    from plugins.operations.content_library import listing
    assert [row['id'] for row in listing(store, filter='published', status='published')['actions']] == ['visible']
    pending = listing(store, filter='published', status='unverified', compact=True)
    assert {row['id'] for row in pending['actions']} == {'review', 'unknown'}
    assert result['pending']['unverified'] == 2
    from plugins.operations.publication_status import platform_published, complete
    with store.connection() as db:
        rows = [dict(row) for row in db.execute('SELECT * FROM actions')]
    assert sum(platform_published(row) for row in rows) == 1
    assert sum(complete(row) for row in rows) == 0


def test_full_unsuccessful_lookup_moves_old_and_new_receipts_to_failure_view(tmp_path):
    from plugins.operations.content_library import detail, listing
    store = Store(tmp_path / 'topic.db')
    tabs = ['已发布', '审核中', '未通过']
    scan = {'error_code': 'PUBLICATION_NOT_VISIBLE', 'candidate_count': 0, 'manager_filters': tabs}
    old_check = {'error_code': scan['error_code'], 'evidence': '创作中心已检查已发布、审核中、未通过；尚未定位到可验证的目标笔记'}
    receipts = {
        'old': {**scan, 'last_check': old_check},
        'new': {'last_check': scan},
        'partial': {**scan, 'last_check': {**scan, 'manager_filters': tabs[:1]}},
        'timeout': {**scan, 'last_check': {'error': '只读核对超时'}},
        'ambiguous': {'last_check': {**scan, 'error_code': 'AMBIGUOUS_PUBLICATION'}},
        'reviewing': {'last_check': scan, 'publication': {'platform': 'reviewing'}},
    }
    with store.connection() as db:
        for key, result in receipts.items():
            db.execute("INSERT INTO actions VALUES (?, '2026-12-04',0,'publish',?,'unknown',?,?,'2026-12-04')",
                       (key, key, json.dumps({'content': {'id': key}}), json.dumps(result)))
    def rows(status):
        return listing(store, filter='published', status=status, compact=True)['actions']
    assert {r['id'] for r in rows('unverified')} == {'partial', 'timeout', 'ambiguous', 'reviewing'}
    failed = rows('failed')
    assert {r['id'] for r in failed} == {'old', 'new'}
    assert all(r['check_failed'] and not r['can_retry'] for r in failed)
    assert detail(store, 'old', publication=True)['action']['check_failed']

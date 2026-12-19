"""Daily reports resolve by operating day independently of manual/debug history."""
from plugins.operations.store import Store
from plugins.operations.feedback import review


def test_reader_prefers_formal_day_and_opens_exact_snapshot(tmp_path):
    from plugins.operations.report_reader import latest_daily, reader
    store = Store(tmp_path / 'reader.db')
    for day, key, extra in [
        ('2026-11-28', 'report:2026-11-28', {}),
        ('2026-11-29', 'report:2026-11-29', {'completed_drafts': 2}),
        ('2026-11-28', 'report:2026-11-28:resume:1', {'resume_attempt': 1}),
        ('2026-11-29', 'report:2026-11-29:manual:m', {'manual_run_id': 'm'}),
        ('2026-11-30', 'report:2026-11-30:manual:debug:x', {'debug_id': 'debug:x'}),
    ]:
        store.put('report', {'day': day, 'markdown': key, **extra}, key)
    with store.connection() as db:
        latest = latest_daily(db, '2026-11-30')
    assert latest['id'] == 'report:2026-11-29'
    assert '2 篇新稿' in latest['headline']
    result = reader(store, record=latest['id'])
    assert result['report']['markdown'] == latest['id']
    assert [v['kind'] for v in result['versions']] == ['daily', 'manual']
    assert reader(store, day='2026-11-30')['versions'][0]['kind'] == 'debug'


def test_effect_review_requires_distinct_manuscripts(tmp_path):
    store = Store(tmp_path / 'review.db')
    day = '2026-11-30'
    def metric(identity, content, value):
        store.put('metric', {'day': day, 'name': '阅读', 'definition': '当天', 'source': '后台',
                             'account_id': 'shop', 'platform': 'forum', 'window_hours': 24,
                             'content_id': content, 'value': value}, identity)
    metric('first', 'a', 12)
    metric('second', 'a', 15)
    assert not review(store, day)['suggestions']
    store.put('content', {'title': '第一篇'}, 'a')
    metric('third', 'b', 11)
    suggestion = review(store, day)['suggestions'][0]
    assert suggestion['evidence'][0]['title'] == '第一篇'
    assert {(e['content_id'], e['value']) for e in suggestion['evidence']} == {('a', 15), ('b', 11)}


def test_legacy_daily_displays_only_its_saved_outcome_and_missing_record_is_explicit(tmp_path):
    import pytest
    from plugins.operations.report_reader import reader
    store = Store(tmp_path / 'legacy.db')
    assert reader(store)['report'] is None
    store.put('report', {'day': '2026-11-29', 'markdown': '平台已发布 3 篇，其中图文一致性待核对 1 篇；不会重复发布。\n'
                           '- 可比较数据不足，不推断优劣'}, 'legacy')
    row = reader(store, record='legacy')['report']
    assert '平台已发布 3 篇' in row['headline']
    assert not row['effect_review']['suggestions']
    with pytest.raises(KeyError):
        reader(store, record='another-topic')

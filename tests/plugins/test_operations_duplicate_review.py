"""Editorial approval never implies permission to repeat an unresolved publication."""

from datetime import UTC, datetime, timedelta

import pytest

from plugins.operations import content, content_library, content_release, manual_schedule, service
from plugins.operations.publication_plan import publish_due
from plugins.operations.store import encoded
from tests.plugins.test_operations_content_review import manuscript, desktop


def add_attempt(store, draft, day, state='unknown'):
    old = {**draft, 'id': 'old-post', 'asset_ids': ['old-cover', *draft['asset_ids']]}
    action = {'kind': 'publish', 'target': content.content_digest(old), 'account_id': 'me', 'content': old}
    with store.connection() as db:
        db.execute("INSERT INTO actions VALUES ('old',?,1,'publish','old',?,?,?,?)",
                   (day, state, encoded(action), encoded({'submitted': True}), '2026-12-03T06:27:35+00:00'))
        db.execute("INSERT INTO commands VALUES ('original','old','publish',?,'done','desktop',0,?)",
                   (encoded(action), encoded({'submitted': True, 'dispatch_state': 'submission_started'})))


def review(store, draft, revision=0):
    return content_release.review(store, draft['id'], {
        'version': 1, 'expected_revision': revision, 'content_revision': content_release.fingerprint(draft)
    })


@pytest.mark.parametrize('state', ['unknown', 'published', 'executing'])
def test_review_separate_from_release_while_same_text_is_unresolved(manuscript, monkeypatch, state):
    store, _, day, draft = manuscript
    add_attempt(store, draft, day, state)
    seen = desktop(store, monkeypatch)
    held = review(store, draft)
    assert held['state'] == 'awaiting_verification' and held['publish_at'] is None
    assert content_library.listing(store, filter='drafts', compact=True)['content'] == []
    row, = content_library.listing(store, filter='pending', compact=True)['content']
    info = row['release']['conflict']
    assert info['id'] == 'old' and info['state'] == state and info['images_changed']
    assert info['image_count'] == len(draft['asset_ids']) + 1
    assert info['created'] == '2026-12-03T06:27:35+00:00'
    assert not publish_due(store, datetime.now(UTC) + timedelta(days=1))
    with pytest.raises(ValueError):
        manual_schedule.change(store, draft['id'], held, now=datetime.now(UTC))
    assert not seen
    if state != 'unknown':
        assert review(store, draft, held['revision'])['publish_at'] is None
        return
    service.resolve_action(store, 'old', 'confirmed_not_published', '已核对原记录未发布')
    assert not publish_due(store, datetime.now(UTC) + timedelta(days=1))
    scheduled = review(store, draft, held['revision'])
    assert scheduled['state'] == 'scheduled' and 'conflict' not in scheduled
    assert not seen


def test_conflict_appearing_after_approval_stops_dispatch(manuscript, monkeypatch):
    store, _, day, draft = manuscript
    scheduled = review(store, draft)
    add_attempt(store, draft, day)
    seen = desktop(store, monkeypatch)
    due = datetime.fromisoformat(scheduled['publish_at']) + timedelta(seconds=1)
    store.execution_now = due
    assert publish_due(store, due)
    with store.connection() as db:
        release = content_release.load(db, draft['id'])
        assert release['state'] == 'awaiting_verification'
        assert release['conflict']['id'] == 'old'
        assert db.execute("SELECT count(*) FROM actions WHERE kind='publish'").fetchone()[0] == 1
    assert not seen


def test_shared_account_conflict_points_to_owning_topic(manuscript):
    store, _, day, draft = manuscript
    directory = store.workspace
    peer = directory.create('同账号另一主题', business=store.scope['business_id'])
    other = directory.store(peer['business_id'], peer['topic_id'])
    add_attempt(other, draft, day)
    with directory.connection() as db:
        db.execute("INSERT INTO account_claims VALUES (?, 'publish', ?, ?, 'old')",
                   (store.scope['account'], content.content_digest(draft), peer['topic_id']))
    held = review(store, draft)
    assert held['conflict']['other_topic']
    assert held['conflict']['topic_id'] == peer['topic_id']
    assert held['conflict']['business_id'] == peer['business_id']
    assert held['publish_at'] is None
    assert not store.snapshot()['actions']


def test_read_only_check_and_successful_prior_post_never_authorize_second_post(manuscript):
    from plugins.operations.review_queue import request_check

    store, _, day, draft = manuscript
    add_attempt(store, draft, day)
    held = review(store, draft)
    request_check(store, held['conflict']['id'])
    with store.connection() as db:
        assert [r[0] for r in db.execute("SELECT kind FROM commands WHERE state='queued'")] == ['verify']
    service.resolve_action(store, 'old', 'published', '人工核对已发布')
    row, = content_library.listing(store, filter='pending', compact=True)['content']
    assert row['release']['conflict']['state'] == 'published'
    assert review(store, draft, held['revision'])['state'] == 'awaiting_verification'
    assert len(store.snapshot()['actions']) == 1

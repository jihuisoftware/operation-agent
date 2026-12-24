"""A later read-only receipt must settle only the original approved publication."""
from datetime import UTC, datetime, timedelta
import json

import pytest

from plugins.operations import content_release, execution_pause, publication_plan, review_queue
from plugins.operations.store import encoded
from tests.plugins import test_operations_content_review as support
from tests.plugins.test_operations_publication_waiting import overdue

manuscript = support.manuscript


def verify(store, result):
    command = store.claim('test-desktop')
    assert command and command['kind'] == 'verify'
    store.acknowledge(command['id'], 'test-desktop', result)
    return command['payload']['verification_action_id']


def matched():
    return {'state': 'submitted', 'evidence': '原笔记及配图一致', 'note_id': 'note',
            'publication': {'execution': 'verified', 'platform': 'published', 'content': 'matched'}}


def original_run(db):
    return db.execute("SELECT * FROM runs WHERE stage='publish'").fetchone()


@pytest.mark.parametrize('new_login_hold', [False, True])
def test_late_match_closes_only_its_read_interruption(manuscript, monkeypatch, new_login_hold):
    store, _, _, draft = manuscript
    overdue(store, draft)
    support.desktop(store, monkeypatch, state='submitted')
    assert publication_plan.publish_due(store, datetime.now(UTC))
    action = verify(store, {'state': 'unknown', 'error_code': 'BROWSER_UNAVAILABLE', 'error': '网页断开',
                            'dispatch_state': 'read_only', 'submitted': False})
    review_queue.request_check(store, action)
    partial = matched()
    partial['publication']['content'] = 'incomplete'
    verify(store, partial)
    with store.connection() as db:
        run = original_run(db)
        assert run['state'] == 'needs_attention'
        assert content_release.load(db, draft['id'])['state'] == 'needs_attention'
        assert execution_pause.load(store, run['id'], db)['state'] == 'paused'
    review_queue.request_check(store, action)
    if new_login_hold:
        with store.connection() as db:
            execution_pause.set_block(store, db, {'error_code': 'AUTH_REQUIRED', 'cause_command_id': 'other'})
    verify(store, matched())
    with store.connection() as db:
        assert db.execute("SELECT state FROM actions WHERE id=?", (action,)).fetchone()[0] == 'published'
        release = content_release.load(db, draft['id'])
        assert original_run(db)['state'] == 'completed'
        assert release['state'] == 'published'
        assert '内容核对一致' in release['detail'] == original_run(db)['detail']
        progress = [json.loads(row[0]) for row in db.execute(
            "SELECT data FROM events WHERE kind='progress' AND json_extract(data,'$.run_id')=? ORDER BY id",
            (run['id'],))]
        assert [item['state'] for item in progress[-2:]] == ['needs_attention', 'completed']
        assert progress[-1]['detail'] == release['detail']
        pause = execution_pause.load(store, run['id'], db)
        assert pause['state'] == 'completed' and pause['error'] == '网页断开'
        block = execution_pause.block(store, db)
        assert (block or {}).get('cause_command_id') == ('other' if new_login_hold else None)
        assert db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0] == 1


@pytest.mark.parametrize('changed', [False, True])
def test_verification_before_release_finalization_respects_approval(manuscript, monkeypatch, changed):
    store, _, _, draft = manuscript
    overdue(store, draft)
    support.desktop(store, monkeypatch, state='submitted')
    finish = publication_plan.finish_release

    def interleave(store, release, state, detail, run):
        if changed:
            with store.connection() as db:
                newer = {**release, 'revision': release['revision'] + 1, 'state': 'cancelled'}
                db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(newer), 'content-release:' + draft['id']))
        verify(store, matched())
        finish(store, release, state, detail, run)

    monkeypatch.setattr(publication_plan, 'finish_release', interleave)
    assert publication_plan.publish_due(store, datetime.now(UTC))
    with store.connection() as db:
        release = content_release.load(db, draft['id'])
        assert release['state'] == ('cancelled' if changed else 'published')
        assert original_run(db)['state'] == ('needs_attention' if changed else 'completed')


def test_fast_check_of_resumed_publication_settles_the_actual_attempt(manuscript, monkeypatch):
    from plugins.operations import execution_resume, runtime
    from tests.plugins.test_operations_publication_recovery import interrupted

    store, draft, pause, now = interrupted(manuscript, monkeypatch)
    support.desktop(store, monkeypatch, state='submitted')
    complete = execution_resume.complete

    def interleave(store, key, body, result):
        verify(store, matched())
        return complete(store, key, body, result)

    monkeypatch.setattr(execution_resume, 'complete', interleave)
    runtime.tick(store, now + timedelta(minutes=3), scheduled=True)
    with store.connection() as db:
        release = content_release.load(db, draft['id'])
        assert release['state'] == 'published'
        assert release['run_id'] == pause['id'] != release['resumed_run_id']
        assert db.execute("SELECT state FROM runs WHERE id=?", (release['resumed_run_id'],)).fetchone()[0] == 'completed'

"""Recover only the approved release whose own desktop command provably stopped before submission."""
from datetime import UTC, datetime, timedelta
import json
import time
from zoneinfo import ZoneInfo

import pytest

from plugins.operations import content_release, execution_pause, publication_plan, publication_recovery, runtime, runtime_resume
from plugins.operations.policy import local_day
from plugins.operations.store import Store, encoded
from tests.plugins import test_operations_content_review as support

manuscript = support.manuscript


def interrupted(manuscript, monkeypatch, *, during_publish=False):
    store, policy, day, draft = manuscript
    noon = datetime.fromisoformat(day).replace(hour=12, tzinfo=ZoneInfo(policy['timezone']))
    now = noon.astimezone(UTC)
    with store.connection() as db:
        settings = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])
        settings.update(work_start='00:00', work_end='23:59')
        db.execute('UPDATE settings SET data=?', (encoded(settings),))
    store.execution_now = now - timedelta(minutes=15)
    support.approve(store, draft)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.publish_at',?) WHERE id=?",
                   (now.isoformat(), 'content-release:' + draft['id']))
    store.execution_now = now
    if not during_publish:
        with store.connection() as db:
            execution_pause.set_block(store, db, {'error_code': 'COMMAND_EXPIRED', 'error': '旧命令超时',
                                                  'submitted': False, 'dispatch_state': 'not_started'})
    store.claim('window', busy=True)
    original = Store.command

    def expire(owner, identity):
        with owner.connection() as db:
            db.execute('UPDATE commands SET expires=? WHERE id=?', (time.time() - 1, identity))
        return original(owner, identity)

    with monkeypatch.context() as scoped:
        scoped.setattr(Store, 'command', expire)
        assert publication_plan.publish_due(store, now)
    with store.connection() as db:
        release = content_release.load(db, draft['id'])
        assert release['state'] == 'paused'
        db.execute("UPDATE objects SET data=json_set(data,'$.paused_at',?) WHERE id=?",
                   (now.isoformat(), 'execution-pause:' + release['run_id']))
        pause = execution_pause.load(store, release['run_id'], db)
        assert pause['submitted'] is False and pause['dispatch_state'] == 'not_started'
        assert pause['day'] == local_day(policy) == day
    return store, draft, pause, now


@pytest.mark.parametrize('during_publish', [False, True])
def test_recovered_tick_probes_then_publishes_the_same_approved_revision_once(manuscript, monkeypatch, during_publish):
    store, draft, pause, now = interrupted(manuscript, monkeypatch, during_publish=during_publish)
    from plugins.operations.execution_resume import paused_runs
    assert '自动继续一次' in paused_runs(store)[0]['error']
    seen = support.desktop(store, monkeypatch)
    runtime.tick(store, now + timedelta(minutes=3), scheduled=True)
    assert [entry['kind'] for entry in seen] == ['account', 'publish']
    assert seen[1]['payload']['content']['id'] == draft['id']
    assert seen[1]['payload']['release_revision'] == 1
    with store.connection() as db:
        assert content_release.load(db, draft['id'])['state'] in ('published', 'needs_attention')
        assert db.execute("SELECT count(*) FROM actions WHERE kind='publish'").fetchone()[0] == 1
        assert db.execute('SELECT state FROM runs WHERE id=?', (pause['id'],)).fetchone()[0] == 'paused'
    assert execution_pause.load(store, pause['id'])['state'] != 'paused'
    assert not paused_runs(store)
    runtime.tick(store, now + timedelta(minutes=4), scheduled=True)
    assert sum(entry['kind'] == 'publish' for entry in seen) == 1


def test_manual_resume_cannot_substitute_another_scheduled_manuscript(manuscript, monkeypatch):
    store, draft, pause, now = interrupted(manuscript, monkeypatch)
    store.put('content_release', {'state': 'scheduled', 'content_id': 'other', 'revision': 1,
              'publish_at': (now - timedelta(minutes=5)).isoformat()}, 'content-release:other')
    seen = support.desktop(store, monkeypatch)
    runtime_resume.resume(pause['id'], {'request_id': 'retry', 'expected_revision': pause['revision']}, store)
    assert [entry['kind'] for entry in seen] == ['account', 'publish']
    assert seen[-1]['payload']['content']['id'] == draft['id']
    with store.connection() as db:
        assert content_release.load(db, 'other')['state'] == 'scheduled'


@pytest.mark.parametrize('reason', ['submitted', 'unknown', 'submit_started', 'missing_receipt'])
def test_no_automatic_replay_if_submission_is_possible(manuscript, monkeypatch, reason):
    store, draft, pause, now = interrupted(manuscript, monkeypatch, during_publish=True)
    command = pause['cause_command_id']
    if reason == 'submit_started':
        store.put('browser_step', {'command_id': command, 'name': 'submit', 'phase': 'started'}, 'submit')
    else:
        with store.connection() as db:
            if reason == 'missing_receipt':
                db.execute("UPDATE commands SET result=json_remove(result,'$.submitted') WHERE id=?", (command,))
            else:
                db.execute("UPDATE actions SET state=? WHERE kind='publish'", (reason,))
    seen = support.desktop(store, monkeypatch)
    assert not publication_recovery.retry_due(store, store.policy()[1], now + timedelta(minutes=1), 1)
    assert not seen
    with store.connection() as db:
        assert content_release.load(db, draft['id'])['state'] == 'paused'


def assert_still_paused(store, pause, tick):
    assert not publication_recovery.retry_due(store, store.policy()[1], tick, 1)
    assert execution_pause.load(store, pause['id'])['state'] == 'paused'
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM objects WHERE kind='execution_resume'").fetchone()


@pytest.mark.parametrize("automatic", [True, False])
def test_layout_hold_preserves_the_single_resume_and_never_probes_the_browser(manuscript, monkeypatch, automatic):
    store, draft, pause, now = interrupted(manuscript, monkeypatch, during_publish=True)
    store.put("block", {"kind": "publish", "version": 1, "error_code": "PUBLISH_LAYOUT_CHANGED",
                        "action_id": "another"}, "publish-layout:another")
    from plugins.operations.execution_resume import paused_runs

    current, = paused_runs(store)
    assert not current["can_resume"] and "图文发布入口" in current["resume_reason"]
    seen = support.desktop(store, monkeypatch)
    if automatic:
        assert_still_paused(store, pause, now + timedelta(minutes=1))
    else:
        with pytest.raises(ValueError, match="图文发布入口"):
            runtime_resume.resume(pause['id'], {"request_id": "resume", "expected_revision": pause["revision"]}, store)
    assert not seen
    with store.connection() as db:
        assert content_release.load(db, draft["id"])["state"] == "paused"
        assert not db.execute("SELECT 1 FROM objects WHERE kind='execution_resume'").fetchone()


@pytest.mark.parametrize('cancelled', [True, False], ids=['cancelled', 'revised'])
def test_no_recovery_without_current_approval(manuscript, monkeypatch, cancelled):
    store, draft, pause, now = interrupted(manuscript, monkeypatch)
    if cancelled:
        content_release.cancel(store, draft['id'], 1)
    else:
        with store.connection() as db:
            db.execute("UPDATE objects SET data=json_set(data,'$.revision',2) WHERE kind='content_release'")
    assert_still_paused(store, pause, now + timedelta(minutes=1))


@pytest.mark.parametrize('held', [True, False], ids=['takeover', 'wake_only'])
def test_no_recovery_without_an_available_window(manuscript, monkeypatch, held):
    from plugins.operations.readiness import takeover
    store, _, pause, now = interrupted(manuscript, monkeypatch)
    if held:
        takeover(store, 'window', True)
    else:
        store.claim('window', wake_only=True, busy=True)
    assert_still_paused(store, pause, now + timedelta(minutes=1))


@pytest.mark.parametrize('delay', [timedelta(seconds=29), timedelta(hours=11, minutes=59)],
                         ids=['too_early', 'after_hours'])
def test_no_recovery_outside_retry_window(manuscript, monkeypatch, delay):
    store, _, pause, now = interrupted(manuscript, monkeypatch)
    assert_still_paused(store, pause, now + delay)


def test_changed_account_after_probe_never_replays_or_reprobes_on_later_ticks(manuscript, monkeypatch):
    store, draft, _, now = interrupted(manuscript, monkeypatch)
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.account_id','') WHERE kind='execution_pause'")
    calls = []

    def changed(owner, kind, payload):
        calls.append(kind)
        return {'state': 'logged_in', 'account_id': 'different'}

    monkeypatch.setattr('plugins.operations.workflow.browser', changed)
    runtime.tick(store, now + timedelta(minutes=1), scheduled=True)
    assert not publication_recovery.retry_due(store, store.policy()[1], now + timedelta(minutes=2), 1)
    assert calls == ['account']
    with store.connection() as db:
        assert content_release.load(db, draft['id'])['state'] == 'paused'
        assert not db.execute("SELECT 1 FROM actions WHERE kind='publish'").fetchone()
        receipt = json.loads(db.execute("SELECT data FROM objects WHERE kind='execution_resume'").fetchone()[0])
        assert receipt['state'] == 'rejected' and '审核账号' in receipt['error']


def test_cancellation_during_read_only_probe_wins_before_publication(manuscript, monkeypatch):
    store, draft, _, now = interrupted(manuscript, monkeypatch)

    def cancel(owner, kind, payload):
        assert kind == 'account'
        content_release.cancel(owner, draft['id'], 1)
        return {'state': 'logged_in', 'account_id': 'me'}

    monkeypatch.setattr('plugins.operations.workflow.browser', cancel)
    runtime.tick(store, now + timedelta(minutes=2), scheduled=True)
    with store.connection() as db:
        assert content_release.load(db, draft['id'])['state'] == 'cancelled'
        assert not db.execute("SELECT 1 FROM actions WHERE kind='publish'").fetchone()
    from plugins.operations.execution_resume import paused_runs
    assert '排期已变更' in paused_runs(store)[0]['error']

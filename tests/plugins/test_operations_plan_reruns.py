from datetime import datetime, UTC, timedelta
import uuid

import pytest

from plugins.operations import plan_reruns, runtime
from plugins.operations.policy import local_day
from plugins.operations.upcoming import upcoming
from tests.plugins.test_operations_workspace_accounts import account_topics


def test_rerun_waits_then_repeats_stage_without_claiming_another_topic_or_day(tmp_path, monkeypatch):
    _, (store, other) = account_topics(tmp_path)
    now = datetime.now(UTC)
    version, policy = store.policy()
    day = local_day(policy, now)
    assert store.lease('existing')
    first = store.start_run(day, 'research', 'daily:original', version)
    body = {'version': version, 'request_id': str(uuid.uuid4())}
    receipt = plan_reruns.enqueue(store, body)
    assert receipt['state'] == 'pending'
    assert plan_reruns.enqueue(store, body) == receipt
    with pytest.raises(ValueError, match='已有'):
        plan_reruns.enqueue(store, {**body, 'request_id': str(uuid.uuid4())})
    assert runtime.tick(store, now, scheduled=True) == '已有运营任务执行中'
    store.finish_run(first, 'completed')
    store.release('existing')
    assert store.start_run(day, 'research', 'daily:another', version) is None
    monkeypatch.setattr(runtime.workflow, 'research', lambda *_: '采集完成')
    assert '本轮已结束' in runtime.tick(store, now, scheduled=True)
    with store.connection() as db:
        rerun = plan_reruns.latest(db)
        assert rerun['state'] == 'completed'
        assert [(step['stage'], step['state']) for step in rerun['steps']] == [('research', 'completed')]
    assert any(step['state'] == 'skipped' and receipt['id'] in step['intent']
               for step in upcoming(store, now)['steps'])
    assert other.start_run(day, 'research', 'daily:another', other.policy()[0])
    assert store.start_run(local_day(policy, now + timedelta(days=1)), 'research', 'daily:another', version)


def test_submission_survives_execution_failure_and_stale_queue_expires(tmp_path, monkeypatch):
    _, (store, other) = account_topics(tmp_path)
    version, policy = store.policy()
    now = datetime.now(UTC)
    body = {'version': version, 'request_id': str(uuid.uuid4())}
    def fail(*_):
        raise ValueError('采集失败')
    monkeypatch.setattr(runtime.workflow, 'research', fail)
    receipt = plan_reruns.enqueue(store, body)
    runtime.tick(store, now, scheduled=True)
    replay = plan_reruns.enqueue(store, body)
    assert replay['id'] == receipt['id'] and replay['state'] == 'failed'
    with store.connection() as db:
        assert '采集失败' in plan_reruns.latest(db)['steps'][0]['detail']
        assert plan_reruns.day_owner(db, local_day(policy, now)) is None
    later = store.start_run(local_day(policy, now), "research", "daily:independent", version)
    assert later
    store.finish_run(later, "completed")
    plan_reruns.enqueue(other, {**body, 'version': other.policy()[0]})
    # Only the expired request is inspected here; the next day's normal tick can run.
    plan_reruns.drain(other, now + timedelta(days=1))
    with other.connection() as db:
        assert plan_reruns.latest(db)['state'] == 'expired'
    store.configure({**policy, 'paused': True}, version)
    with pytest.raises(ValueError, match='恢复'):
        plan_reruns.enqueue(store, {'version': store.policy()[0], 'request_id': str(uuid.uuid4())})


def test_independent_release_can_run_between_manual_stages(tmp_path, monkeypatch):
    from plugins.operations import publication_plan
    _, (store, _) = account_topics(tmp_path)
    now = datetime.now(UTC)
    version, policy = store.policy()
    policy['modules']['report'] = True
    version = store.configure(policy, version)
    plan_reruns.enqueue(store, {'version': version, 'request_id': str(uuid.uuid4())})
    calls = []
    def release_due(*_):
        if calls == ['research']:
            calls.append('release')
            return True
        return False
    monkeypatch.setattr(publication_plan, 'publish_due', release_due)
    monkeypatch.setattr(runtime.workflow, 'research', lambda *_: calls.append('research') or '采集完成')
    monkeypatch.setattr(runtime, 'daily_report', lambda *args, **kwargs: calls.append('report'))
    for _ in range(3):
        runtime.tick(store, now, scheduled=True)
    assert calls == ['research', 'release', 'report']
    with store.connection() as db:
        assert plan_reruns.latest(db)['state'] == 'completed'

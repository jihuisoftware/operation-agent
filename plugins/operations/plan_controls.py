"""Explicit plan controls shared by the simplified UI and existing Cron service."""
from .policy import now_iso
from .store import encoded


def continue_today(store, day, version, policy, request):
    from .collection_ledger import load, save
    from .policy import stored_policy

    key = 'daily-continue:' + day
    last = load(store, key) or {}
    if last.get('version') == version and last.get('request') == request:
        return last
    previous = load(store, f'policy:{version - 1}')
    writing_only = False
    if policy['modules']['content'] and previous and last.get('version') != version:
        old = stored_policy(previous['policy'])
        writing_only = (old['draft_goal'] != policy['draft_goal']
                        and {**old, 'draft_goal': policy['draft_goal']} == policy)
    # A continue request must not become an automatic retry for failures that happen later.
    with store.connection() as db:
        targets = [identity for identity, stage in db.execute(
            "SELECT id,stage FROM runs WHERE day=? AND slot LIKE 'daily:%' AND state='failed'", (day,))
            if not writing_only or stage in ('topics', 'content')]
    intent = {'day': day, 'request': request, 'version': version, 'retry_targets': targets,
              'writing_only': writing_only}
    save(store, 'daily_continue', key, intent)
    return intent


def control(store, body, *, approved_queues=None):
    version, policy = store.policy()
    if body.get('version') != version:
        raise ValueError('配置已变更，请刷新后再操作')
    action = body.get('action')
    if action in {'pause', 'resume'}:
        policy.update(paused=action == 'pause', enabled=True)
        version = store.configure(policy, version, activation=True, approved_queues=approved_queues)
        from .runtime import ensure_schedule
        ensure_schedule(store)
        return {'version': version}
    if action == 'retry_organize':
        from .upstream_retry import enqueue
        return enqueue(store,body)
    if action == 'run':
        from .workspace_execution import check_running
        check_running(store)
        if not policy['enabled'] or policy['paused']:
            raise ValueError('请先启用或恢复当前主题的运营计划')
        from .runtime import ensure_schedule
        from datetime import datetime, UTC
        from .daily_tasks import period
        import uuid
        local, within = period(policy,datetime.now(UTC))
        if not within:
            raise ValueError('当前在运营时段外，进入时段后自动继续')
        request = str(uuid.UUID(body.get('request_id') or str(uuid.uuid4())))
        job_id = ensure_schedule(store)
        day = local.date().isoformat()
        intent = continue_today(store, day, version, policy, request)
        if intent.get('writing_only'):
            return {'job_id': job_id, 'detail': '已按新稿目标继续，本次仅重试选题和写稿的失败任务'}
        return {'job_id':job_id,'detail':'已安排继续，后台将在下一轮检查当天未完成的步骤'}

    raise ValueError('未知计划操作')


def check_cancelled(store):
    from .execution_pause import guard
    guard(store)
    from .workspace_execution import check_running
    check_running(store)
    if not store.manual_run_id:
        return
    from .collection_ledger import load
    value = load(store, store.manual_run_id)
    if value and value.get('state') == 'cancelled':
        from .analysis_runs import AnalysisCancelled
        raise AnalysisCancelled('已取消快速首轮')


def cancel_first(store, identity):
    from .collection_ledger import load
    value = load(store, identity)
    if not identity.startswith('quick:') or not value:
        raise ValueError('首轮记录不存在')
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        value.update(state='cancelled', detail='用户取消首轮，已提交动作仍须核对', ended=now_iso())
        db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(value), identity))
        db.execute("UPDATE commands SET state='cancelled' WHERE state='queued' AND json_extract(payload,'$.manual_run_id')=?", (identity,))
        db.execute("UPDATE actions SET state='cancelled' WHERE state='queued' AND json_extract(data,'$.manual_run_id')=?", (identity,))
    return {'state': 'cancelled'}

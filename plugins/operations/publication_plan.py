"""Select only approved manuscripts whose scheduled publication time has arrived."""
from datetime import datetime, UTC

from .outcomes import StageSkipped, describe
from .policy import local_day
from .store import encoded


def choose(store, policy, day, content_id):
    from .debug_authorization import allowed
    from .content_release import manuscript
    debug = bool(getattr(store, 'debug_id', None))
    if debug and not allowed(store, policy, 'publish'):
        raise StageSkipped('本次调试发布尚未授权')
    from .publication_recovery import for_resume
    release = for_resume(store) or scheduled_release(store, content_id, human_only=debug)
    return manuscript(store, release['content_id']), release


def scheduled_release(store, content_id=None, *, human_only=False):
    releases = [row for row in store.objects('content_release') if row['state'] == 'scheduled'
                and (not human_only or row.get('reviewer') == 'human')
                and (content_id is None or row['content_id'] == content_id)]
    now = getattr(store, 'execution_now', None) or datetime.now(UTC)
    due = [row for row in releases if row.get('publish_at') and datetime.fromisoformat(row['publish_at']) <= now]
    if due:
        return min(due, key=lambda row: datetime.fromisoformat(row['publish_at']))
    if releases:
        raise StageSkipped('已排期，尚未到发布时间')
    raise StageSkipped('没有人工审核通过且已排期的稿件' if human_only else '等待人工审核或自动审核通过后排期')


def publish_due(store, now, *, content_id=None):
    version, policy = store.policy()
    if not policy['enabled'] or policy['paused'] or not policy['modules']['publish']:
        return False
    from .operator_plan import publication_slots
    releases = [row for row in store.objects('content_release') if row['state']=='scheduled'
                and row.get('publish_at') and (content_id is None or row['content_id']==content_id)]
    slots = publication_slots(store,policy,now,releases)
    due = [(key,release) for key,release in slots if datetime.fromisoformat(release['publish_at'])<=now]
    if not due or not store.online():
        return False
    from .execution.layout_holds import warning
    with store.connection() as db:
        if warning(db, "publish"):
            return False
    (scheduled_day,stage,slot), release = min(due,key=lambda item:item[1]['publish_at'])
    from .publication_conflict import hold_if_due_conflict
    if hold_if_due_conflict(store, release):
        return True
    from .automatic_schedule import defer_for_capacity
    if defer_for_capacity(store, release, policy, now):
        return False
    from .workflow import publish
    from .execution_pause import ExecutionPaused
    run = store.start_run(scheduled_day,stage,slot,version)
    if not run:
        with store.connection() as db:
            if not db.execute('SELECT 1 FROM runs WHERE day=? AND stage=? AND slot=?',(scheduled_day,stage,slot)).fetchone():
                return False
    state, detail = 'needs_attention', '此前排期执行已开始，请先核对执行记录；不会自动重发'
    if run:
        try:
            from .execution_preflight import verify_for_start
            verify_for_start(store, version)
            result = publish(store, policy, local_day(policy, now), version, content_id=release['content_id'])
            state, detail = describe('publish', result)
        except ExecutionPaused as exc:
            state, detail = 'paused', str(exc)
        except (ValueError, StageSkipped) as exc:
            state, detail = 'needs_attention', str(exc)
        store.finish_run(run, state, detail)
    finish_release(store, release, state, detail, run)
    return True


def finish_release(store, release, state, detail, run):
    with store.connection() as db:
        release.update(state='published' if state == 'completed' else state, detail=detail, run_id=run)
        changed = db.execute("UPDATE objects SET data=? WHERE id=? AND json_extract(data,'$.revision')=? "
                             "AND json_extract(data,'$.state')='scheduled'",
                             (encoded(release), 'content-release:' + release['content_id'], release['revision']))
        if changed.rowcount and run and state == 'needs_attention':
            from .publication_completion import settle_release
            settle_release(store, db, release['content_id'], run)

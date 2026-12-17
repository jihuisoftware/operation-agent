"""Whole-plan reruns belong to one topic ledger and one local operating day."""
import json
import logging
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .policy import local_day, now_iso, stored_policy


def day_owner(db, day):
    # Only a successful rerun replaces the rest of the regular schedule.
    return db.execute(
        "SELECT id,state FROM plan_reruns WHERE day=? AND state IN ('pending','running','completed') ORDER BY rowid DESC LIMIT 1",
        (day,),
    ).fetchone()


def enqueue(store, body):
    try:
        request = 'rerun:' + str(uuid.UUID(str(body.get('request_id'))))
    except ValueError as exc:
        raise ValueError('重跑请求标识无效') from exc
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        previous = db.execute('SELECT * FROM plan_reruns WHERE id=?', (request,)).fetchone()
        if previous:
            if previous['version'] != body.get('version'):
                raise ValueError('同一请求标识不能用于不同规则版本')
            return dict(previous)
        version, raw = db.execute('SELECT version,data FROM settings WHERE id=1').fetchone()
        policy = json.loads(raw)
        if version != body.get('version'):
            raise ValueError('计划已变更，请刷新后重新确认')
        from .business_run import active
        if not active(store, db):
            raise ValueError('请先启用或恢复本主题及所属业务')
        scope = db.execute("""SELECT b.paused OR b.archived OR t.archived
            FROM directory.topics t JOIN directory.businesses b ON t.business_id=b.id
            WHERE t.id=? AND b.id=?""", (store.scope['id'], store.scope['business_id'])).fetchone()
        if not scope or scope[0] or not policy['enabled'] or policy['paused']:
            raise ValueError('请先启用或恢复本主题及所属业务')
        day = local_day(policy)
        if db.execute("SELECT 1 FROM plan_reruns WHERE day=? AND state IN ('pending','running')", (day,)).fetchone():
            raise ValueError('该主题已有排队或执行中的重跑批次')
        if db.execute("SELECT 1 FROM directory.requests WHERE topic_id=? AND state IN ('pending','running')",
                      (store.scope['id'],)).fetchone():
            raise ValueError('已有手动批次，请等该批次结束后重跑')
        from .assistant_flow import current
        workflow = current(db)
        db.execute("INSERT INTO objects VALUES (?,'workflow_batch',?,?)",
                   ('workflow-batch:manual:' + request, json.dumps({'version': workflow['version']}), now_iso()))
        db.execute("INSERT INTO plan_reruns VALUES (?,?,?,'pending',?,?,NULL)",
                   (request, day, version, '已加入重跑队列', now_iso()))
        return dict(db.execute('SELECT * FROM plan_reruns WHERE id=?', (request,)).fetchone())


def latest(db):
    row = db.execute('SELECT * FROM plan_reruns ORDER BY rowid DESC LIMIT 1').fetchone()
    if not row:
        return None
    from .manual import LABELS
    steps = db.execute('SELECT stage,state,detail FROM runs WHERE day=? AND slot=? ORDER BY rowid',
                       (row['day'], 'manual:' + row['id']))
    return {**dict(row), 'steps': [{**dict(step), 'title': LABELS.get(step['stage'], step['stage'])} for step in steps]}


def remaining_slots(store, policy, day, now):
    from .assistant_flow import CUSTOM, queue_view
    from .daily_tasks import INBOX, internal_slots
    from .message_intake import scan_enabled

    view = queue_view(store, day, 'day:' + day)
    modules = {key for key, enabled in policy['modules'].items() if enabled}
    slots = list(internal_slots(store, policy, day))
    if view.workflow_nodes is not None:
        modules.intersection_update(node['id'] for node in view.workflow_nodes)
        for node in view.workflow_nodes:
            if node['type'] in CUSTOM:
                modules.add(node['id'])
                slots.append((node['id'], 'daily:workflow:' + str(view.workflow_version)))
    if policy['allowed']['comment']:
        slots.append(('comments', 'daily:outreach'))
    slots.append(('report', 'daily:close'))
    zone = ZoneInfo(policy['timezone'])
    start = datetime.fromisoformat(day + 'T' + policy['work_start']).replace(tzinfo=zone)
    end = datetime.fromisoformat(day + 'T' + policy['work_end']).replace(tzinfo=zone)
    interval = timedelta(minutes=policy['inbox_interval'])
    bucket = start + max(0, (now - start) // interval) * interval
    inbox = [stage for stage, kind in INBOX.items() if stage in modules and (stage == 'dm' or scan_enabled(store, policy, kind))]
    while bucket < end:
        slots.extend((stage, 'poll:' + bucket.strftime('%H:%M')) for stage in inbox)
        bucket += interval
    return [(stage, slot) for stage, slot in slots if stage in modules]


def finish(store, row, state, detail, slots=()):
    stamp = now_iso()
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM leases WHERE id='account' AND token=?", (store.lease_token,)).fetchone():
            return '执行租约已更换，等待当前执行器记录结果'
        if slots:
            reason = '因整套计划已重跑，跳过本次常规排程；批次 ' + row['id']
            before = db.total_changes
            db.executemany("INSERT OR IGNORE INTO runs VALUES (?,?,?,?,?,'skipped',?,?,?)",
                           [(uuid.uuid4().hex, row['day'], stage, slot, row['version'], reason, stamp, stamp)
                            for stage, slot in slots])
            detail += f'，跳过 {db.total_changes - before} 个剩余常规步骤'
        db.execute('UPDATE plan_reruns SET state=?,detail=?,ended=? WHERE id=?',
                   (state, detail, stamp, row['id']))
    return detail


def drain(store, now):
    """Advance at most one stage while holding the ordinary topic execution lease."""
    from .assistant_flow import pin
    from .manual import advance
    from .publication_plan import publish_due

    with store.connection() as db:
        if not db.execute("SELECT 1 FROM plan_reruns WHERE state IN ('pending','running') LIMIT 1").fetchone():
            return None
        db.execute('BEGIN IMMEDIATE')
        version, raw = db.execute('SELECT version,data FROM settings WHERE id=1').fetchone()
        policy = stored_policy(json.loads(raw))
        day = local_day(policy, now)
        db.execute("UPDATE plan_reruns SET state='expired',detail='运营日已结束',ended=? "
                   "WHERE day<? AND state IN ('running','pending')", (now_iso(), day))
        row = db.execute("SELECT * FROM plan_reruns WHERE day=? AND state IN ('pending','running')", (day,)).fetchone()
        if not row:
            return None
        db.execute("UPDATE plan_reruns SET state='running',detail='正在执行重跑批次' WHERE id=?", (row['id'],))
    if row['version'] != version or policy['paused'] or not policy['enabled']:
        return finish(store, row, 'expired', '计划已暂停或规则已变更，请重新确认')
    try:
        from .progress import bind
        bind(store, now, row['id'])
        from .automatic_schedule import schedule_pending
        schedule_pending(store, now)
        if publish_due(store, now):
            return '已处理独立排期稿件，重跑批次等待下一轮'
        pin(store, day, 'manual:' + row['id'])
        state, detail = advance(store, now, row['id'], one_stage=True, expected_version=row['version'])
        if state == 'running':
            return detail
        if state != 'completed':
            return finish(store, row, 'interrupted', detail)
        return finish(store, row, 'completed', '本轮已结束', remaining_slots(store, policy, day, now))
    except Exception as exc:
        logging.getLogger(__name__).exception("Plan rerun failed: %s", row['id'])
        return finish(store, row, 'failed', str(exc))

"""Inspectable occurrences; cancellation wins the same UNIQUE claim used by execution."""
from datetime import datetime, timedelta, UTC
import json
import uuid
from zoneinfo import ZoneInfo

from .policy import now_iso
from .progress import STEPS

CANCEL_REASON = '人工取消本次步骤'


def upcoming(store, now=None):
    version, policy = store.policy()
    now = (now or datetime.now(UTC)).astimezone(ZoneInfo(policy['timezone']))
    from .readiness import refresh
    readiness = refresh(store, now)
    from .assistant_flow import daily_steps, queue_view
    steps = [{**item(day, stage, slot, None), 'readiness': readiness.get(stage, {'ready': True})}
             for day, stage, slot in daily_steps(store, policy, now)] if policy['enabled'] else []
    from .content_repair import upcoming_repairs
    steps.extend(upcoming_repairs(store, version, policy, now))
    for occurrence in report_occurrences(policy, now):
        day = occurrence['day']
        nodes = queue_view(store, day, 'day:' + day).workflow_nodes
        if nodes is None or any(n['id'] == 'report' for n in nodes):
            steps.append(occurrence)
    manual = pending_manual(store)
    running, steps, manual = queue_snapshot(store, now.date(), steps, manual)
    return {'version': version, 'topic': policy['topic'], 'paused': policy['paused'] or bool(store.workspace and store.workspace.blocked(store.scope)),
            'day': now.date().isoformat(), 'tomorrow': (now.date() + timedelta(days=1)).isoformat(),
            'timezone': policy['timezone'], 'running': running, 'steps': steps, 'manual': manual}


def report_occurrences(policy, now):
    if not policy['enabled'] or not policy['modules']['report']:
        return
    for date in (now.date(), now.date() + timedelta(days=1)):
        day = date.isoformat()
        close = datetime.fromisoformat(day + 'T' + policy['work_end']).replace(tzinfo=now.tzinfo)
        if close > now and (not policy['deadline'] or day <= policy['deadline'][:10]):
            yield item(day, 'report', 'daily:close', close.isoformat())


def queue_snapshot(store, day, steps, manual):
    def key(step):
        return step['day'], step['stage'], step['slot']

    with store.connection() as db:
        db.execute('BEGIN')
        running = [dict(row) for row in db.execute("""SELECT id,day,stage,slot,started,
            coalesce((SELECT json_extract(e.data,'$.detail') FROM events e WHERE e.kind='progress'
                AND json_extract(e.data,'$.run_id')=runs.id ORDER BY e.id DESC LIMIT 1), detail) AS detail
            FROM runs WHERE state='running' ORDER BY started""")]
        # Recheck both lists against the same snapshot used for running rows.
        keys = json.dumps([key(step) for step in steps + manual])
        claims = {tuple(row[:3]): row[3] for row in db.execute("""SELECT day,stage,slot,state FROM runs
            WHERE (day,stage,slot) IN (SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),
            json_extract(value,'$[2]') FROM json_each(?))""", (keys,))}
        from .plan_reruns import day_owner
        held_days = {date for date in {s['day'] for s in steps} if day_owner(db, date)}
        steps = [s for s in steps if key(s) not in claims and s['day'] not in held_days]
        manual = [s for s in manual if claims.get(key(s), 'pending') in ('pending', 'cancelled')]
        for step in manual:
            step['state'] = claims.get(key(step), 'pending')
        for row in db.execute("""SELECT day,stage,slot,state,detail FROM runs WHERE day BETWEEN ? AND ?
                AND (state='cancelled' OR (state='skipped' AND detail LIKE '因整套计划已重跑%')) AND (slot LIKE 'daily:%' OR slot LIKE 'poll:%')""",
                              (day.isoformat(), (day + timedelta(days=1)).isoformat())):
            step = item(*row[:3], None, row['state'])
            step['intent'] = row['detail']
            steps.append(step)
    for run in running:
        run['title'] = STEPS.get(run['stage'], (run['stage'],))[0]
        run['batch_id'] = run['slot'][7:] if run['slot'].startswith('manual:') else None
    return running, steps, manual


def item(day, stage, slot, due, state='pending', execution_id=None):
    title, intent = STEPS.get(stage, (stage, '执行主题流程中的自定义步骤'))[:2]
    return {'day': day, 'stage': stage, 'slot': slot, 'due': due, 'state': state,
            'title': title, 'intent': intent, 'execution_id': execution_id}


def pending_manual(store):
    if store.workspace:
        from .workspace_upcoming import pending
        return pending(store)
    return []


def cancel(store, body, now=None):
    view = upcoming(store, now)
    key = tuple(body.get(k) for k in ('day', 'stage', 'slot', 'execution_id'))
    found = next((s for s in [*view['steps'], *view['manual']]
                  if tuple(s[k] for k in ('day', 'stage', 'slot', 'execution_id')) == key), None)
    if body.get('version') != view['version']:
        raise ValueError('规则已变化，请刷新后重试')
    if not found:
        with store.connection() as db:
            row = db.execute('SELECT state FROM runs WHERE day=? AND stage=? AND slot=?', key[:3]).fetchone()
        if row:
            detail = '步骤已开始执行' if row[0] == 'running' else '步骤已结束'
            raise ValueError(f'步骤或规则已变化：{detail}，无法取消')
        raise ValueError('步骤或规则已变化，请刷新后重试')
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT version FROM settings WHERE id=1').fetchone()[0] != body['version']:
            raise ValueError('规则已变化，请刷新后重试')
        row = db.execute('SELECT state FROM runs WHERE day=? AND stage=? AND slot=?', key[:3]).fetchone()
        if row and row['state'] != 'cancelled':
            raise ValueError('步骤已经开始或完成，不能取消待执行步骤')
        if not row:
            stamp = now_iso()
            db.execute('INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)',
                       (uuid.uuid4().hex, *key[:3], body['version'], 'cancelled', CANCEL_REASON, stamp, stamp))
            db.execute("INSERT INTO events(at,kind,data) VALUES (?,'step_cancelled',?)", (stamp, json.dumps(found, ensure_ascii=False)))
    return {'state': 'cancelled'}

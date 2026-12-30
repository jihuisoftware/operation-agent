"""Automatic reviews use the existing publication ledger; scheduling never submits a post."""
from datetime import datetime, UTC
from zoneinfo import ZoneInfo
import json

from .content_release import manuscript, load, review
from .automatic_review import decision_current


def topic_capacity(policy, day, db):
    used = db.execute("SELECT count(DISTINCT coalesce(json_extract(data,'$.publication_reservation_id'),id)) FROM actions WHERE kind='publish' AND day=? AND state!='cancelled'", (day,)).fetchone()[0]
    from .publication_attempts import site_count
    return max(0, policy['limits']['publish'] - used - site_count(db,day))


def capacity(store, policy, day, db, *, at=None):
    remaining = topic_capacity(policy, day, db)
    if store.workspace:
        from .account_calendar import saved_calendar
        calendar = saved_calendar(store, db)
        limits = json.loads(db.execute("SELECT data FROM directory.preferences WHERE id='limits'").fetchone()[0])
        account = store.scope['account'] if 'account' in store.scope else store.workspace.resolve(store.scope['business_id'], store.scope['id'])['account']
        instant = at or datetime.fromisoformat(day + 'T12:00:00').replace(tzinfo=ZoneInfo(policy['timezone']))
        shared_day = instant.astimezone(ZoneInfo(limits.get('_timezone', 'Asia/Shanghai'))).date().isoformat()
        from .execution import principals
        principal = policy.get("account_id") or principals.publication_owner(db, account)
        charged = principals.used(db, account, "xiaohongshu", principal, "publish", shared_day)
        remaining = min(remaining, max(0, (calendar['limit'] if calendar else limits['publish']) - charged))
    return remaining


def schedule_one(store, identity, now=None):
    if getattr(store, 'debug_id', None):
        return None
    now = now or getattr(store, 'execution_now', None) or datetime.now(UTC)
    draft = manuscript(store, identity)
    if draft.get('require_operator_release'):
        return None
    decision = draft.get('automatic_review') or {}
    version, policy = store.policy()
    if not policy['enabled'] or policy['paused'] or not policy['modules']['publish']:
        return None
    with store.connection() as db:
        previous = load(db, identity)
        if previous and previous['state'] != 'cancelled':
            return previous
        if not decision_current(db, draft, decision):
            return None
        if db.execute("SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?", (identity,)).fetchone():
            return None
    try:
        return review(store, identity, {'expected_revision': (previous or {}).get('revision', 0),
                      'version': version, 'content_revision': decision['content_revision']}, automatic=decision)
    except ValueError as exc:
        store.event('automatic_schedule_waiting', {'content_id': identity, 'reason': str(exc)})
        return None


def schedule_pending(store, now):
    from .account_calendar import drain
    drain(store, now)
    from .review_policy import get
    settings = get(store)
    if settings['mode'] == 'manual' or store.policy()[1].get('manual_confirmation'):
        return
    from .kanban_review import review_next
    review_next(store, settings)
    with store.connection() as db:
        rows = db.execute("SELECT id FROM objects c WHERE kind='content' "
            "AND json_extract(data,'$.automatic_review.approved')=1 "
            "AND json_extract(data,'$.automatic_review.policy_revision')=? "
            "AND NOT EXISTS(SELECT 1 FROM objects r WHERE r.id='content-release:'||c.id AND json_extract(r.data,'$.state')!='cancelled') "
            "AND NOT EXISTS(SELECT 1 FROM actions a WHERE a.kind='publish' AND json_extract(a.data,'$.content.id')=c.id) "
            "ORDER BY created,id LIMIT 50", (settings['revision'],)).fetchall()
    for row in rows:
        schedule_one(store, row['id'], now)


def defer_for_capacity(store, release, policy, now):
    from .policy import local_day
    from .account_calendar import assign, quota_available
    from .store import encoded
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=?", (release['content_id'],)).fetchone():
            return False
        if capacity(store, policy, local_day(policy,now), db, at=now)>0 and quota_available(store,db,policy,now):
            return False
        current = load(db, release['content_id'])
        if current and current['revision'] == release['revision'] and current['state'] == 'scheduled':
            if current.get('confirmed_target'):
                current.update(state='needs_attention', detail='已确认时段额度不足，请重新确认发布时间')
            else:
                assign(store, db, policy, now, current)
            db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(current), 'content-release:' + release['content_id']))
    return True

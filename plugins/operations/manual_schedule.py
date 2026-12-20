"""Operator changes to one already approved release in its owning topic."""
from datetime import datetime, UTC, timedelta
import uuid

from . import account_calendar, content_release
from .assistant_calendar import checked_release
from .store import encoded


def change(store, identity, body, *, now=None):
    immediate = now is not None
    if immediate:
        desired = now
    else:
        now = datetime.now(UTC)
        desired = datetime.fromisoformat(body['publish_at'])
        if desired.tzinfo is None or desired <= now:
            raise ValueError('请选择未来的发布时间')
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if immediate:
            from .execution.layout_holds import require_available
            require_available(db, "publish")
        release, policy = checked_release(store, identity, db)
        from .content_edits import latest_action
        current = content_release.manuscript(store, identity)
        if latest_action(db, identity, current):
            raise ValueError('稿件已有发布动作，请查看发布记录')
        if db.execute("SELECT 1 FROM runs WHERE stage='publish' AND slot=? AND state='running'",
                      (f"content-release:{identity}:{release['revision']}",)).fetchone():
            raise ValueError('发布已开始，请查看执行记录')
        if (release['revision'] != body.get('expected_revision')
                or release['content_revision'] != body.get('content_revision')):
            raise ValueError('排期或稿件已变化，请刷新后重试')
        if release.get('reviewer') == 'automatic':
            from .automatic_review import authorize_decision
            authorize_decision(db, current, release.get('automatic_review') or {})
        stamp, reason = account_calendar.allocation(store, db, policy, now - timedelta(microseconds=1),
                                                   release, requested=desired)
        if not stamp:
            raise ValueError(reason or '该时段不可用')
        release.update(state='scheduled', revision=release['revision'] + 1, publish_at=stamp, detail='')
        release['confirmed_target'] = {k: release[k] for k in ('account_id', 'account_scope', 'publish_at')}
        db.execute("UPDATE objects SET data=? WHERE kind='content_release' AND id=?",
                   (encoded(release), 'content-release:' + identity))
        store.write_event(db, 'publication_now_requested' if immediate else 'publication_rescheduled',
                          {'content_id': identity, 'publish_at': stamp, 'revision': release['revision']})
    return release


def publish_now(store, identity, body):
    from .publication_plan import publish_due
    if not store.online():
        raise ValueError('桌面网页执行器离线，请连接后再发布')
    token = uuid.uuid4().hex
    if not store.lease(token):
        raise ValueError('当前有任务执行中，请稍后再试')
    try:
        now = datetime.now(UTC)
        change(store, identity, body, now=now)
        publish_due(store, now, content_id=identity)
        with store.connection() as db:
            return content_release.load(db, identity)
    finally:
        store.release(token)

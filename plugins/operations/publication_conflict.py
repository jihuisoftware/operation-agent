"""Keep editorial approval while withholding a duplicate's publication slot."""

from .action_admission import ActionDeferred
from .publication_attempts import SUCCEEDED, unsubmitted


def hold(store, release, conflict, content):
    original = conflict.result['blocking_action']
    info = {key: original.get(key) for key in ('id', 'state', 'created', 'business_id', 'topic_id')}
    if store.workspace:
        info['other_topic'] = bool(info.get('topic_id') and info['topic_id'] != store.scope['id'])
        if not info['other_topic']:
            info.update(business_id=store.scope['business_id'], topic_id=store.scope['id'])
    if conflict.image_ids is not None:
        info['image_count'] = len(conflict.image_ids)
        info['images_changed'] = conflict.image_ids != content.get('asset_ids', [])
    release.update(state='awaiting_verification', publish_at=None, conflict=info, detail=reason(info['state']))


def reason(state):
    if state in SUCCEEDED:
        return '同一账号已发布相同标题和正文，不会重复发布。'
    if state in ('queued', 'executing'):
        return '同一账号有相同标题和正文的发布任务正在处理，请等待原任务结束。'
    if state == 'cleared':
        return '原记录已确认未发布，请重新检查并安排本稿的发布时间。'
    return '同一账号有相同标题和正文的发布记录，需先核对原发布结果。'


def refresh_status(db, release):
    # Reflect local verification results without changing approval or reserving a slot on read.
    info = release['conflict']
    if info.get('other_topic'):
        return
    row = db.execute("SELECT * FROM actions WHERE kind='publish' AND id=?", (info['id'],)).fetchone()
    if row:
        state = 'cleared' if unsubmitted(db, dict(row)) else row['state']
        info['state'] = state
        release['detail'] = reason(state)


def blocked(store, db, release, content, *, preview_at=None):
    from .content import content_digest
    from .publication_attempts import guard
    from .publication_shared import history

    from .content_edits import latest_action
    action = {'kind': 'publish', 'account_id': release['account_id'], 'target': content_digest(content)}
    try:
        guard(db, action)
        history(store, db, action)
    except ActionDeferred as exc:
        # A conversation confirming a specific time must never acknowledge a different outcome.
        if preview_at:
            raise ValueError('同一内容有发布记录，请先核对原帖再确认排期') from exc
        if latest_action(db, release['content_id'], content):
            raise ValueError('本稿已有发布动作，请在发布记录中核对') from exc
        hold(store, release, exc, content)
        return True
    return False


def assign_after_review(store, db, policy, now, release, content, preview_at):
    from .account_calendar import assign
    if not blocked(store, db, release, content, preview_at=preview_at):
        assign(store, db, policy, now, release, preview_at=preview_at)


def hold_if_due_conflict(store, release):
    """A competing attempt can appear after approval, including in another topic."""
    import json
    from .content_release import load, fingerprint
    from .store import encoded

    identity = release['content_id']
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        current = load(db, identity)
        if not current or current['state'] != 'scheduled' or current['revision'] != release['revision']:
            return False
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='content'", (identity,)).fetchone()
        if not row:
            return False
        content = json.loads(row[0])
        if fingerprint(content) != current['content_revision']:
            return False
        from .content_edits import latest_action
        if latest_action(db, identity, content) or not blocked(store, db, current, content):
            return False
        current['revision'] += 1
        db.execute("UPDATE objects SET data=? WHERE id=? AND kind='content_release'",
                   (encoded(current), 'content-release:' + identity))
        return True

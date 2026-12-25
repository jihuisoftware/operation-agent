"""One idle retry per failed daily text check, scoped to the original manuscript and day."""
import json

from .content_release import fingerprint
from .review_scores import VERSION
from .revision_lineage import CURRENT


def enqueue(store, draft, decision, error):
    from .model_errors import ModelOutputError, ModelServiceUnavailable

    if (getattr(store, 'daily_writing', False) and draft.get('review_pending')
            and not getattr(error, 'writing_retry_used', False)
            and isinstance(error, (ModelOutputError, ModelServiceUnavailable, TimeoutError, ConnectionError))
            and draft.get('review_policy_revision') == decision['policy_revision']
            and draft.get('version') == decision['operating_version']
            and not (draft.get('manual') or draft.get('review_control_revision') or draft.get('require_operator_release'))):
        decision.update(retry_pending=True, reason='检查暂不可用，今日空闲时可自动复检一次：' + str(error))


def candidate(store, day, version, revision):
    with store.connection() as db:
        rows = db.execute(f"""
            SELECT c.id,c.data FROM objects c WHERE c.kind='content'
              AND json_extract(c.data,'$.day')=?
              AND json_extract(c.data,'$.automatic_review.retry_pending')=1
              AND json_extract(c.data,'$.automatic_review.approved')=0
              AND json_extract(c.data,'$.version')=?
              AND json_extract(c.data,'$.review_policy_revision')=?
              AND json_extract(c.data,'$.review_pending')=1
              AND {CURRENT}
              AND NOT EXISTS (SELECT 1 FROM objects WHERE id='content-release:'||c.id)
              AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.kind='publish'
                              AND json_extract(a.data,'$.content.id')=c.id)
            ORDER BY c.created,c.id""", (day, version, revision))
        for identity, data in rows:
            draft = json.loads(data)
            decision = draft['automatic_review']
            if any(draft.get(key) for key in ('manual', 'debug_id', 'kanban_target', 'require_operator_release',
                                              'review_control_revision')):
                continue
            if (decision.get('rubric') == VERSION and decision.get('operating_version') == version
                    and decision.get('policy_revision') == revision and decision.get('content_revision') == fingerprint(draft)):
                return {**draft, 'id': identity}


def review_window(store, policy, now):
    from .daily_tasks import period
    from .review_policy import get

    local, opened = period(policy, now)
    day = local.date().isoformat()
    if (not opened or not policy['enabled'] or policy['paused'] or not policy['modules']['content']
            or policy.get('manual_confirmation') or getattr(store, 'debug_id', None)
            or (policy['deadline'] and day > policy['deadline'][:10])):
        return
    settings = get(store)
    if settings['mode'] != 'manual':
        return day, settings


def retry_next(store, now):
    # The dispatcher holds the topic lease. The replacement decision consumes the
    # marker even on a second model error, without changing the production run.
    from .automatic_review import evaluate
    from .automatic_schedule import schedule_one
    from .model_budget import remaining_calls

    version, policy = store.policy()
    window = review_window(store, policy, now)
    if not window:
        return
    day, settings = window
    draft = candidate(store, day, version, settings['revision'])
    if remaining_calls(store, policy, day) < 1:
        return
    if not draft:
        from .content_repair import repair_next
        return repair_next(store, day, version, policy, settings, now)
    try:
        decision = evaluate(store, draft, settings, retry=True)
    except ValueError as exc:
        store.event('automatic_review_retry_skipped', {'content_id': draft['id'], 'reason': str(exc)})
        return
    if decision['approved']:
        schedule_one(store, draft['id'], now)

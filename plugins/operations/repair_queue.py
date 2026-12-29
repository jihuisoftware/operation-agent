"""Select one rejected daily manuscript. The run ledger owns the per-root repair limit."""
import json

from .content_release import fingerprint
from .review_scores import VERSION
from .revision_lineage import CURRENT

MAX_REPAIRS = 2
MAX_TECHNICAL_RETRIES = 1


def next_repair(draft, claims):
    root = draft.get('revision_root_id') or draft['id']
    attempt = 1
    interruptions = 0
    for index in range(1, MAX_REPAIRS + MAX_TECHNICAL_RETRIES + 1):
        # Keep the original slot for existing runs and pending cancellation requests.
        slot = f'repair:{root}' if index == 1 else f'repair-{index}:{root}'
        if slot not in claims:
            return slot, attempt
        state, technical = claims[slot]
        if state not in ('needs_attention', 'failed'):
            return None
        if technical:
            interruptions += 1
        else:
            attempt += 1
        if attempt > MAX_REPAIRS or interruptions > MAX_TECHNICAL_RETRIES:
            return None
    return None


def editorial_policy(policy):
    # These two limits govern new inputs only. Never carry over a publication decision.
    return {**policy, 'draft_goal': None, 'limits': {**policy['limits'], 'source': None}}


def compatible_versions(db, version, policy):
    from .policy import stored_policy

    allowed = {version}
    while version > 1:
        version -= 1
        row = db.execute("SELECT data FROM objects WHERE kind='policy' AND id=?", (f'policy:{version}',)).fetchone()
        if not row or editorial_policy(stored_policy(json.loads(row[0])['policy'])) != editorial_policy(policy):
            break
        allowed.add(version)
    return allowed


def eligible(draft, versions, settings):
    decision = draft['automatic_review']
    if any(draft.get(key) for key in ('manual', 'manual_revision', 'debug_id', 'manual_run_id',
                                      'kanban_target', 'require_operator_release', 'review_control_revision',
                                      'visual_error', 'visual_set_id')):
        return False
    return (draft.get('production_input') and draft.get('draft_mode') != 'new_variant'
            and draft.get('version') in versions and decision.get('operating_version') in versions
            and decision.get('rubric') == VERSION and not decision.get('control_revision')
            and draft.get('review_policy_revision') == settings['revision'] == decision.get('policy_revision')
            and decision.get('content_revision') == fingerprint(draft))


def needs_redesign(visual, score, settings):
    return (visual.get('pass') is False or bool(visual.get('issues') or visual.get('unrelated_pages'))
            or (settings['mode'] == 'score' and score is not None and score < settings['threshold']))


def repair_kind(db, draft, settings):
    from .visual_review import evidence

    decision = draft['automatic_review']
    if (draft.get("quality") or {}).get("preflight"):
        return "text", draft["quality"]
    if decision.get('check_interrupted'):
        return 'check', {}
    if draft.get('cover_error') and draft.get('designer_required'):
        return 'cover', {'reason': draft['cover_error']}
    if draft.get('review_pending'):
        # A quota edit can interrupt the first check after the cover was saved.
        if draft.get('asset_ids') and decision['operating_version'] > draft['version']:
            return 'check', {}
        return None
    text = draft.get('quality') or {}
    scores = decision.get('scores') or {}
    threshold = settings['threshold'] if settings['mode'] == 'score' else 0
    revise = text.get('pass') is False or bool(text.get('issues')) or (scores.get('text') is not None and scores['text'] < threshold)
    editable = draft.get('designer_required') and draft.get('cover_origin') != 'user_selected'
    visual = decision.get('visual_feedback')
    if revise and editable and not visual:
        # Older rejections skipped page review. Check the current pages at execution time.
        return 'combined', {}
    visual = visual or evidence(db, decision)
    if not visual or visual.get('pass') is None:
        if revise:
            return 'text', text
        return ('check', {}) if visual else None
    if editable and needs_redesign(visual, scores.get('visual'), settings):
        return ('combined' if revise else 'cover'), visual
    return ('text', text) if revise else None


def candidates(store, day, version, policy, settings):
    with store.connection() as db:
        versions = compatible_versions(db, version, policy)
        claims = {slot: (state, technical) for slot, state, technical in db.execute("""
            SELECT r.slot, r.state, t.id IS NOT NULL FROM runs r
            LEFT JOIN objects t ON t.id='repair-interruption:'||r.id AND t.kind='repair_interruption'
            WHERE r.day=? AND r.stage='content_repair'""", (day,))}
        rows = db.execute(f"""
            SELECT c.id,c.data FROM objects c JOIN runs r ON r.id=json_extract(c.data,'$.run_id')
            WHERE c.kind='content' AND json_extract(c.data,'$.day')=? AND r.day=?
              AND r.stage='content' AND r.slot LIKE 'daily:%' AND r.state='completed'
              AND json_extract(c.data,'$.automatic_review.approved')=0
              AND coalesce(json_extract(c.data,'$.automatic_review.retry_pending'),0)=0
              AND {CURRENT}
              AND NOT EXISTS (SELECT 1 FROM objects WHERE id='content-release:'||c.id)
              AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.kind='publish' AND json_extract(a.data,'$.content.id')=c.id)
              AND NOT EXISTS (SELECT 1 FROM objects j WHERE j.kind='designer_cover_job'
                  AND json_extract(j.data,'$.origin_id')=c.id AND (json_extract(j.data,'$.state') IN ('running','queued','unknown')
                      OR json_extract(j.data,'$.dispatch_pending')=1))
            ORDER BY c.created,c.id""", (day, day))
        for identity, data in rows:
            draft = {**json.loads(data), 'id': identity}
            pending = next_repair(draft, claims)
            if pending and eligible(draft, versions, settings):
                action = repair_kind(db, draft, settings)
                if action:
                    yield draft, *action, *pending

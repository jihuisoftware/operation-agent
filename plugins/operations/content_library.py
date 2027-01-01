"""Filter before paging; content lists carry summaries rather than source snapshots."""
import json
import time

from .revision_lineage import CURRENT
from .attention import CONTENT as NEEDS_WORK
from .content_release import fingerprint, load
from .content_edits import action_match, latest_action
from .publication_attempts import retryable
from .execution import action_revisions, layout_holds
from . import draft_feedback, publication_sources, review_listing
from .publication_status import CHECK_FAILED_SQL, PLATFORM_PUBLISHED_SQL, UNVERIFIED_PUBLICATION_SQL

STATES = {
    'unverified': ('submitted', 'unknown'), 'all': (), 'in_progress': ('queued', 'executing'),
    # Older Desktop clients still request the combined filter.
    'needs_attention': ('submitted', 'unknown', 'blocked'),
    'published': ('published', 'confirmed'), 'failed': ('failed', 'cancelled', 'blocked', 'confirmed_not_published'),
}
JOIN = ("FROM objects c LEFT JOIN objects r ON r.id='content-release:'||c.id AND r.kind='content_release' "
        "LEFT JOIN actions a ON a.rowid=(SELECT max(x.rowid) FROM actions x WHERE x.kind='publish' "
        "AND json_extract(x.data,'$.content.id')=c.id AND " + action_match("x") + ") WHERE c.kind='content'")
FILTERS = {'drafts': CURRENT + " AND a.id IS NULL AND COALESCE(json_extract(r.data,'$.state'),'') NOT IN ('scheduled','waiting_slot','awaiting_verification')",
           'pending': "a.id IS NULL AND json_extract(r.data,'$.state') IN ('scheduled','waiting_slot','awaiting_verification')", '': CURRENT}


def summaries(rows):
    result = []
    for row in rows:
        value = dict(row)
        value.pop('cursor', None)
        if 'manuscript_json' in value:
            manuscript = json.loads(value.pop('manuscript_json'))
            value['content_revision'] = fingerprint(manuscript)
            if manuscript.get("work_name"):
                value["work_name"] = manuscript["work_name"]
        value['asset_ids'] = json.loads(value.pop('assets') or '[]')
        value['release'] = json.loads(value.pop('release_json') or 'null')
        value['automatic_review'] = json.loads(value.pop('automatic_review_json', None) or 'null')
        value['publication'] = json.loads(value.pop('publication_json', None) or 'null')
        result.append(value)
    return result


def listing(store, before=0, filter='', record='', status='all', compact=False):
    by_review = compact and filter == 'drafts' and status in review_listing.OUTCOMES
    if filter not in {'', 'drafts', 'pending', 'published', 'needs_work'} or (status not in STATES and not by_review):
        raise ValueError('内容筛选条件无效')
    size = 24 if compact else 100
    with store.connection() as db:
        db.execute('BEGIN')
        counts = {key: db.execute('SELECT count(*) ' + JOIN + ' AND ' + condition).fetchone()[0] for key, condition in FILTERS.items() if key}
        counts['published'] = db.execute("SELECT count(*) FROM actions WHERE kind='publish'").fetchone()[0]
        if filter == 'published':
            return publications(store, db, before, record, status, size, compact, counts)
        condition = NEEDS_WORK if filter == 'needs_work' else (CURRENT if record and filter != 'pending' else FILTERS[filter])
        if filter == 'needs_work':
            counts['needs_work'] = db.execute("SELECT count(*) FROM objects c WHERE c.kind='content' AND " + NEEDS_WORK).fetchone()[0]
        params = []
        if by_review:
            condition += f" AND ({review_listing.OUTCOME})=?"
            params.append(status)
        fields = (f"({review_listing.OUTCOME}) AS review_outcome,c.rowid AS cursor,c.id,c.created,c.data AS manuscript_json,(SELECT version FROM settings WHERE id=1) AS policy_version,json_extract(c.data,'$.title') AS title,"
                  "substr(json_extract(c.data,'$.body'),1,140) AS excerpt,json_extract(c.data,'$.asset_ids') AS assets,"
                  "json_extract(c.data,'$.day') AS basis_day,json_extract(c.data,'$.parent_content_id') AS parent_content_id,"
                  "json_extract(c.data,'$.manual_revision') AS manual_revision,a.id AS publication_action_id,a.state AS publication_state,"
                  "json_extract(c.data,'$.quality.pass') AS quality_pass,substr(json_extract(c.data,'$.quality.reason'),1,240) AS quality_reason,"
                  "json_extract(c.data,'$.cover_error') AS cover_error,json_extract(c.data,'$.automatic_review') AS automatic_review_json,"
                  "CASE WHEN r.id IS NOT NULL THEN json_object('revision',json_extract(r.data,'$.revision'),'state',json_extract(r.data,'$.state'),'publish_at',json_extract(r.data,'$.publish_at'),"
                  "'source_signatures',json_extract(r.data,'$.source_signatures'),"
                  "'conflict',json_extract(r.data,'$.conflict'),'reviewer',json_extract(r.data,'$.reviewer'),'account_id',json_extract(r.data,'$.account_id'),'detail',substr(json_extract(r.data,'$.detail'),1,300)) END AS release_json")
        rows = db.execute('SELECT ' + (fields if compact else 'c.rowid AS cursor,c.*') + ' ' + JOIN + ' AND ' + condition +
                          " AND (?='' OR c.id=?) AND (?=0 OR c.rowid<?) ORDER BY c.rowid DESC LIMIT ?",
                          (*params, record, record, before, before, size + 1)).fetchall()
        page = rows[:size]
        result = {'actions': [], 'counts': counts, 'compact': compact, 'has_active': active(db),
                  'next': str(page[-1]['cursor']) if len(rows) > size else None}
        if compact:
            if filter == 'drafts':
                from .creative_decisions import count
                result['declined_count'] = count(store, db)
                result['review_counts'] = review_listing.counts(db, JOIN, FILTERS['drafts'])
            result['content'] = summaries(page)
            draft_feedback.annotate(db, result['content'])
            if filter == 'pending':
                result['layout_review'] = layout_holds.summary(db, 'publish')
            from .asset_consent import annotate as annotate_consent
            annotate_consent(db, result["content"])
            from .recycle_materials import annotate_missing
            publication_sources.annotate(db, result["content"], page)
            annotate_missing(db,page,result['content'])
            from .publication_waiting import annotate
            annotate(db, result['content'])
        else:
            from .dashboard.library_api import content_data
            result.update(content_data(db, page))
        return result


def active(db):
    return bool(db.execute("SELECT 1 FROM actions WHERE kind='publish' AND state IN ('queued','executing') LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM leases WHERE id='account' AND expires>?", (time.time(),)).fetchone()
                or db.execute("SELECT 1 FROM objects WHERE kind='publication_tracking' AND json_extract(data,'$.state') IN ('active','checking','queued') LIMIT 1").fetchone())


def publications(store, db, before, record, status, size, compact, counts):
    from . import publication_progress as progress
    states = STATES[status]
    state_filter = '1=1' if not states else 'a.state IN (' + ','.join('?' for _ in states) + ')'
    params = list(states)
    if status == 'published':
        state_filter, params = PLATFORM_PUBLISHED_SQL, []
    if status == 'unverified':
        state_filter, params = UNVERIFIED_PUBLICATION_SQL, []
    if status == 'failed':
        state_filter = f'({state_filter} OR {CHECK_FAILED_SQL})'
    fields = (f"{PLATFORM_PUBLISHED_SQL} IS TRUE AS platform_published, {CHECK_FAILED_SQL} IS TRUE AS check_failed,"
              "CASE WHEN a.state IN ('failed','blocked','cancelled') THEN a.result END AS retry_result,"
              "a.rowid AS cursor,a.id,a.created,a.state AS publication_state,a.id AS publication_action_id,"
              "json_extract(a.data,'$.content.id') AS content_id,json_extract(a.data,'$.content.title') AS title,"
              "substr(json_extract(a.data,'$.content.body'),1,140) AS excerpt,json_extract(a.data,'$.content.asset_ids') AS assets,"
              "json_extract(a.result,'$.verified_at') AS checked_at,json_extract(a.result,'$.verification_stale') AS verification_stale,"
              "CASE WHEN json_extract(a.data,'$.release_revision')>0 OR json_extract(a.data,'$.human_review')>0 "
              "THEN 'approved' END AS review_outcome,"
              "json_extract(a.result,'$.publication') AS publication_json,NULL AS release_json")
    if status == 'in_progress':
        state_filter, params = 'q.position IS NOT NULL', []
    elif status != 'all':
        state_filter = f'({state_filter}) AND q.position IS NULL'
    cursor = 'q.position' if status == 'in_progress' else 'a.rowid'
    direction, compare = ('ASC', '>') if status == 'in_progress' else ('DESC', '<')
    columns = fields if compact else 'a.*'
    rows = db.execute(progress.QUEUE + ' SELECT ' + progress.FIELDS + ',' + columns +
                      f', {cursor} AS page_cursor' + progress.JOIN + "WHERE a.kind='publish' AND " + state_filter +
                      f" AND (?='' OR a.id=?) AND (?=0 OR {cursor}{compare}?) ORDER BY {cursor} {direction} LIMIT ?",
                      (*params, record, record, before, int(before or 0), size + 1)).fetchall()
    page = rows[:size]
    actions = summaries(page) if compact else [action_revisions.present(store, r) for r in page]
    notice = layout_holds.summary(db, 'publish')
    if compact:
        action_revisions.annotate(store, db, actions)
        pause = layout_holds.message('publish') if notice else None
        from .review_queue import load as tracking
        for item in actions:
            if item['publication_state'] in ('submitted', 'unknown'):
                state = tracking(db, item['id'])
                item['tracking'] = {k: state[k] for k in ('state', 'next_check_at', 'attempts') if k in state}
            item['publish_step'] = json.loads(item['publish_step']) if item['publish_step'] else None
            receipt = item.pop('retry_result')
            state = item['publication_state']
            item['publish_pause'] = pause
            item['can_retry'] = not pause and not item['queue_phase'] and (bool(item['check_failed']) or state == 'confirmed_not_published' or (receipt is not None and retryable(
                db, {'id': item['id'], 'created': item['created'], 'kind': 'publish', 'state': state, 'result': receipt}, operator=True)))
    in_queue = db.execute(progress.QUEUE + 'SELECT count(*) FROM queue').fetchone()[0]
    return {'actions': actions, 'counts': counts, 'compact': compact, 'queue_count': in_queue, 'layout_review': notice,
            'has_active': bool(in_queue) or active(db), 'next': str(page[-1]['page_cursor']) if len(rows) > size else None}


def detail(store, identity, *, publication=False):
    with store.connection() as db:
        action = db.execute(f"SELECT *, {CHECK_FAILED_SQL} IS TRUE AS check_failed FROM actions WHERE id=? AND kind='publish'", (identity,)).fetchone() if publication else None
        if publication and not action:
            raise ValueError('发布记录不存在')
        if action:
            content = json.loads(action['data']).get('content', {})
            identity = content.get('id') or ''
        else:
            row = db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()
            if not row:
                raise ValueError('稿件不存在')
            content = json.loads(row[0])
        settings = db.execute('SELECT version,data FROM settings WHERE id=1').fetchone()
        version, policy = settings['version'], json.loads(settings['data'])
        target_account = policy['account_id']
        if not target_account and store.workspace:
            target_account = db.execute('SELECT a.identity FROM directory.accounts a JOIN directory.businesses b ON b.account=a.id WHERE b.id=?', (store.scope['business_id'],)).fetchone()[0]
        if not action:
            action = latest_action(db, identity, content)
        content = {**content, 'id': identity, 'content_revision': fingerprint(content), 'policy_version': version,
                   'release': load(db, identity), 'publication_state': action['state'] if action else None,
                   'publication_action_id': action['id'] if action else None}
        from .asset_consent import annotate as annotate_consent
        annotate_consent(db, [content])
        publication_sources.annotate(db, [content])
        from .source_refresh import available
        if available(db, identity, content, policy):
            content["source_refresh"] = True
        draft_feedback.annotate(db, [content])
        decision = content.get('automatic_review') or {}
        if not publication and decision.get('content_revision') == content['content_revision']:
            from .visual_review import evidence
            content['visual_check'] = evidence(db, decision)
        content['target_account'] = json.loads(action['data']).get('account_id') if action else target_account
        from .publication_waiting import annotate
        annotate(db, [content])
        options = editor_options(db, content)
        from .training.application import detail as training_detail
        report = training_detail(store, db, policy, content)
        if report is not None:
            options["training_application"] = report
        if card := (content.get("selected_topic") or {}).get("creative_brief"):
            from .creative_cards import visible_record
            if not publication:
                from .creative_decisions import offer
                if decision := offer(store, db, content):
                    # Older desktops treat any non-decline decision as restoring a held draft.
                    if decision["action"] == "rebind":
                        options["creative_rebind"] = decision
                    else:
                        options["decision_offer"] = decision
            visible_record(store, db, policy, content, card)
            if not publication:
                from .creative_preview import describe
                if preview := describe(db, content):
                    options["creative_preview"] = preview
        if publication:
            from .publication_measurements import entry_key
            if key := entry_key(store, db, action, version):
                options["measurement_key"] = key
    return {'content': content, **options, 'action': action_revisions.present(store, action) if action else None}


def editor_options(db, content):
    sources = [dict(r) for r in db.execute("SELECT id,json_extract(data,'$.title') AS title,json_extract(data,'$.url') AS url,json_extract(data,'$.state') AS state "
                    "FROM objects WHERE kind='source' AND (id IN (SELECT value FROM json_each(?)) OR rowid IN "
                    "(SELECT rowid FROM objects WHERE kind='source' ORDER BY rowid DESC LIMIT 100))", (json.dumps(content.get('source_ids', [])),))]
    assets = [dict(r) for r in db.execute("SELECT id,json_extract(data,'$.name') AS name,json_extract(data,'$.revoked') AS revoked "
                    "FROM objects WHERE kind='asset' AND json_extract(data,'$.authorized')=1 AND (id IN (SELECT value FROM json_each(?)) OR rowid IN "
                    "(SELECT rowid FROM objects WHERE kind='asset' ORDER BY rowid DESC LIMIT 100))", (json.dumps(content.get('asset_ids', [])),))]
    return {'sources': sources, 'assets': assets}

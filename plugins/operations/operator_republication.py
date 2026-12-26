"""An explicit retry authorizes one unchanged, previously attempted manuscript."""
import json

from .content_release import debug_publication, fingerprint, load


def after_unpublished(db, row):
    from .publication_status import unlocated_publication
    return (row['state'] == 'confirmed_not_published' or unlocated_publication(db, row['id'])
            or cancelled_unlocated_retry(db, row))


def cancelled_unlocated_retry(db, row):
    """Older dispatchers cancelled a queued retry but left its original check in actions.result."""
    if row['state'] != 'cancelled' or row['kind'] != 'publish':
        return False
    from .publication_status import CHECK_FAILED_SQL
    command = db.execute("SELECT id,state,worker FROM commands WHERE action_id=? AND kind='publish' ORDER BY rowid DESC LIMIT 1",
                         (row['id'],)).fetchone()
    if not command or command['state'] != 'cancelled' or command['worker'] is not None:
        return False
    events = db.execute("SELECT kind,data FROM events WHERE kind IN ('manual_retry','unlocated_publication_retried') "
                        "AND json_extract(data,'$.action_id')=? ORDER BY id DESC LIMIT 2", (row['id'],)).fetchall()
    if len(events) != 2 or events[0]['kind'] != 'manual_retry' or events[1]['kind'] != 'unlocated_publication_retried':
        return False
    if json.loads(events[0]['data']).get('command_id') != command['id']:
        return False
    receipt = json.loads(events[1]['data']).get('receipt')
    return receipt == json.loads(row['result']) and bool(db.execute(
        f"SELECT {CHECK_FAILED_SQL} FROM (SELECT 'unknown' AS state, ? AS result)", (row['result'],)).fetchone()[0])


def prepare(store, db, action, row, policy):
    if action['kind'] != 'publish':
        return action
    scheduled = action.get('release_revision', action.get('human_review'))
    if not debug_publication(action) and (scheduled or policy['allowed']['publish']):
        return action
    if not after_unpublished(db, row):
        return action
    # Keep the original batch and grant on its historical action; the new command belongs to the click.
    data = {k: v for k, v in action.items() if k not in
            ('debug_authorization', 'manual_run_id', 'run_id', 'step_id', 'resume_key', 'debug_id')}
    data['operator_republication'] = True
    problem = manuscript_problem(db, data)
    if problem:
        raise ValueError(problem)
    from .content_release import validate
    data['source_signatures'] = validate(store, data['content'])
    return data


def manuscript_problem(db, data):
    content = data['content']
    identity = content.get('id')
    current = db.execute("SELECT data FROM objects WHERE id=? AND kind='content'", (identity,)).fetchone()
    if not current or fingerprint(json.loads(current[0])) != fingerprint(content):
        return '稿件已变化或不存在，请按当前版本重新发布'
    if not data.get('release_revision', data.get('human_review')) and (content.get('kanban_target') or load(db, identity)):
        return '稿件已有独立审核或排期，请按当前版本发布'
    return ''


def command_problem(db, command, data, policy):
    issued = db.execute("SELECT 1 FROM events WHERE kind='manual_retry' AND json_extract(data,'$.command_id')=? "
                        "AND json_extract(data,'$.action_id')=? AND json_extract(data,'$.snapshot_id')=?",
                        (command['id'], command['action_id'], data.get('snapshot_id'))).fetchone()
    if not issued:
        return '重新发布凭据与当前稿件不匹配'
    from .publication_sources import current
    if not current(db, data["content"], data, policy):
        return '重发前来源依据已变化，请刷新稿件'
    for asset in data['content']['asset_ids']:
        if not db.execute("SELECT 1 FROM objects WHERE kind='asset' AND id=? AND json_extract(data,'$.authorized')=1 "
                          "AND coalesce(json_extract(data,'$.revoked'),0)=0", (asset,)).fetchone():
            return '重发稿件的配图已失效，请更新图片'
    return manuscript_problem(db, data)

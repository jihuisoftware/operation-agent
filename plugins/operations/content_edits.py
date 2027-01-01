"""Update the current manuscript in place, retaining old text and action snapshots for audit."""

from .content_release import load
from .policy import now_iso
from .store import encoded


def action_match(action='a', content='c'):
    return (f"COALESCE(json_extract({action}.data,'$.content.edit_revision'),0)="
            f"COALESCE(json_extract({content}.data,'$.edit_revision'),0)")


def latest_action(db, identity, content):
    return db.execute("SELECT * FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=? "
                      "AND COALESCE(json_extract(data,'$.content.edit_revision'),0)=? ORDER BY rowid DESC LIMIT 1",
                      (identity, content.get('edit_revision', 0))).fetchone()


def write(db, identity, current, value, *, feedback_version=None):
    active = db.execute("SELECT 1 FROM actions WHERE kind='publish' AND json_extract(data,'$.content.id')=? "
                        "AND state IN ('queued','executing') LIMIT 1", (identity,)).fetchone()
    if active:
        raise ValueError('这篇内容正在发布，请等待当前执行结束后再编辑')
    revision = current.get('edit_revision', 0) + 1
    from .creative_preview import inherit
    inherit(current, value)
    release = load(db, identity)
    stamp = now_iso()
    from .draft_feedback import check_replacement
    value["edit_revision"] = revision
    check_replacement(db, identity, current, value, feedback_version)
    from .writing_learning import edit_signal
    history = {'content_id': identity, 'content': current, 'release': release, 'replaced_at': stamp}
    if current.get('writing_skill'):
        value.setdefault('writing_skill', current['writing_skill'])
    signal = edit_signal(current, value)
    if signal:
        history['writing_edit'] = signal
    db.execute("INSERT INTO objects VALUES (?,'content_edit_history',?,?)",
               (f'content-edit:{identity}:{revision}', encoded(history), stamp))
    if release and release['state'] != 'cancelled':
        release.update(state='cancelled', revision=release['revision'] + 1,
                       detail='内容已修改，原审核与排期已失效；请重新审核并设置发布时间')
        db.execute('UPDATE objects SET data=? WHERE id=?', (encoded(release), 'content-release:' + identity))
    if current.get('kanban_target'):
        value.update(kanban_target=current['kanban_target'], require_operator_release=True)
    value.pop('parent_content_id', None)
    if current.get('parent_content_id'):
        value['parent_content_id'] = current['parent_content_id']
    value.update(revision_root_id=current.get('revision_root_id') or identity,
                 created=current.get('created', stamp), updated=stamp)
    db.execute("UPDATE objects SET data=? WHERE id=? AND kind='content'", (encoded(value), identity))

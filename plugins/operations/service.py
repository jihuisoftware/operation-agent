"""Human management commands; intentionally not exposed as model tools."""
import hashlib
import json
from datetime import date
import uuid
import time

from .policy import local_day, now_iso, permitted
from .store import encoded


def resolve_action(store, identity, state, evidence):
    from .action_history import resolve
    result = resolve(store, identity, state, evidence)
    from .workspace_execution import sync_actions
    with store.connection() as db:
        sync_actions(store, db)
    return result


def retry_action(store, identity, *, expected=None):
    from .execution_preflight import RetryProbe, verify_for_retry
    result = _queue_retry(store, identity, expected)
    if isinstance(result, RetryProbe):
        # Release the action transaction while the Desktop claims the read-only account command.
        try:
            verify_for_retry(store, result)
            return _queue_retry(store, identity, result.revision, checked_probe=result)
        except Exception as exc:
            from .publication_progress import finish
            with store.connection() as db:
                finish(db, identity, result.token, exc)
            raise
    return result


def _queue_retry(store, identity, expected, *, checked_probe=None):
    from . import messages
    messages.initialize(store)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM actions WHERE id=?", (identity,)).fetchone()
        if expected:
            from .assistant_scope import fingerprint
            if not row or fingerprint(dict(row))!=expected:
                raise ValueError('动作已变化，请重新核对')
        from .publication_attempts import retryable
        known_failure = (row and row['kind'] == 'publish'
                         and retryable(db, dict(row), operator=True))
        if not row or (row["state"] != "confirmed_not_published" and not known_failure):
            raise ValueError("只有人工确认未执行成功的动作才能重新执行；未知结果先核对")
        cfg = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
        if checked_probe is not None:
            from .workspace_execution import check_running
            from .readiness import web_block_reason
            check_running(store, db=db)
            if cfg['version'] != checked_probe.version or web_block_reason(db):
                raise ValueError('账号核对期间规则或网页接管状态已变化，请刷新后重试')
        policy, action = json.loads(cfg["data"]), json.loads(row["data"])
        if row["kind"]=="dm":
            raise ValueError("私信不会重复投递，请在原会话核对处理")
        if not messages.can_reserve(store, db, action, retry_id=identity):
            raise ValueError('消息已由人工办理或转交')
        original = action
        from .operator_republication import prepare
        action = prepare(store, db, action, row, policy)
        effective = policy
        from .content_release import requires_review
        from .debug_authorization import dispatch_problem
        problem = dispatch_problem(store, db, action, cfg['version'], policy)
        if problem:
            raise ValueError(problem)
        if requires_review(action) or action.get('operator_republication'):
            effective = {**policy, 'allowed': {**policy['allowed'], 'publish': True}}
        reason = permitted(effective, action)
        if reason:
            raise ValueError(reason)
        day = local_day(policy)
        count = db.execute("SELECT count(*) FROM actions WHERE day=? AND kind=? AND id!=? AND state!='cancelled'",
                           (day, row["kind"], identity)).fetchone()[0]
        from .account_calendar import action_limit
        limit = min(policy["limits"][row["kind"]], action_limit(store, db, row["kind"], policy["limits"]))
        if count >= limit:
            raise ValueError("达到每日额度")
        from .action_admission import check_replay
        check_replay(store, db, action, identity, operator=True)
        if checked_probe is None:
            from .web_control import release_for_task
            release_for_task(store, db, login_check=row['kind'] == 'publish')
            if row['kind'] == 'publish':
                from .execution_preflight import publish_retry_probe
                return publish_retry_probe(store, db, row, cfg['version'], action['account_id'])
        from .execution_pause import clear_expiry
        if checked_probe is not None:
            from .execution_pause import block
            if block(store, db):
                raise ValueError('账号刚发生新的中断，请重新发布以检查最新状态')
        else:
            held = clear_expiry(store, db)
            if held:
                raise ValueError(held)
        if checked_probe is not None:
            from .publication_progress import finish
            finish(db, identity, checked_probe.token)
        from .publication_snapshot import capture
        action = capture(db, action, cfg['version'], policy)
        recorded = {**original, 'snapshot_id': action['snapshot_id']} if action.get('operator_republication') else action
        db.execute('UPDATE actions SET data=? WHERE id=?', (encoded(recorded), identity))
        if row['state'] in ('unknown', 'submitted') or (row['state'] == 'cancelled' and action.get('operator_republication')):
            # Preserve the observed attempt. A prior in-flight check must not resolve a later attempt.
            from .review_queue import load, save
            store.write_event(db, 'unlocated_publication_retried', {'action_id': identity, 'receipt': json.loads(row['result'])})
            db.execute("UPDATE commands SET state='cancelled' WHERE kind='verify' AND state='queued' AND json_extract(payload,'$.verification_action_id')=?", (identity,))
            save(db, identity, {**load(db, identity), 'command_id': None, 'state': 'done', 'next_check_at': None})
        from .phone_control import stamp
        payload = stamp(store, db, {**action, "policy_version": cfg["version"]})
        db.execute("UPDATE actions SET state='queued',version=?,day=? WHERE id=?", (cfg["version"], day, identity))
        command = uuid.uuid4().hex
        kind = "publish" if row["kind"] == "publish" else "interact"
        db.execute("INSERT INTO commands VALUES (?,?,?,?,'queued',NULL,?,'{}')",
                   (command, identity, kind, encoded(payload), time.time() + 120))
        from .workspace_execution import sync_actions
        sync_actions(store, db)
        store.write_event(db, "manual_retry", {"day": day, "action_id": identity, "command_id": command, "snapshot_id": action.get("snapshot_id")})
    return command


def cancel_action(store, identity):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("UPDATE actions SET state='cancelled' WHERE id=? AND state='queued'", (identity,)).rowcount
        if not changed:
            raise ValueError("动作已开始或已结束，不能假定取消成功；请暂停并核对结果")
        db.execute("UPDATE commands SET state='cancelled' WHERE action_id=? AND state='queued'", (identity,))
        from .workspace_execution import sync_actions
        sync_actions(store, db)


def revoke_asset(store, identity):
    version, policy = store.policy()
    with store.connection() as db:
        row = db.execute("SELECT data FROM objects WHERE kind='asset' AND id=?", (identity,)).fetchone()
        if not row:
            raise ValueError("素材不存在")
        data = json.loads(row[0])
        data["revoked"] = True
        db.execute("UPDATE objects SET data=? WHERE id=?", (encoded(data), identity))
    from .workspace_resources import save_asset
    save_asset(store, identity)
    # Revoke already queued snapshots as well; in-flight workers check version before each step.
    store.configure(policy, version)
    store.event("asset_revoked", {"id": identity})


def add_record(store, kind, body):
    if kind == "metric":
        from .metric_basis import normalized
        body = normalized(body)
        body["day"] = date.fromisoformat(body["day"]).isoformat()
        if not all(body.get(key) for key in ("id", "name", "definition", "source")):
            raise ValueError("指标需包含稳定导入 ID、日期、名称、口径和来源")
        return store.put(kind, body, "metric:" + body["id"])
    if kind == "content":
        from .content import validate_content
        body = {key: body[key] for key in ('title', 'body', 'asset_ids', 'source_ids')}
        validate_content(body, store.objects("source"), [a for a in store.objects("asset") if a.get('authorized') and not a.get("revoked")])
        digest = hashlib.sha256(encoded(body).encode()).hexdigest()
        identity = store.put(kind, {**body, "manual": True, 'ready': bool(body['asset_ids']), 'state': 'pending_review' if body['asset_ids'] else 'needs_material',
                               'version': store.policy()[0], "day": local_day(store.policy()[1]), "created": now_iso()}, digest)
        if not body['asset_ids']:
            from .content_release import fingerprint, manuscript
            from .designer_apply import fill_missing
            from .content_recovery import mark_missing
            saved = manuscript(store, identity)
            if not saved['asset_ids']:
                try:
                    fill_missing(store, identity, {'version': store.policy()[0], 'content_revision': fingerprint(saved)})
                except ValueError as exc:
                    mark_missing(store, saved, str(exc))
        return identity
    if kind == "task":
        if not isinstance(body.get("text"), str) or not body["text"].strip():
            raise ValueError("任务不能为空")
        return store.put(kind, {**body, "day": local_day(store.policy()[1])})
    raise ValueError("不支持的业务记录")

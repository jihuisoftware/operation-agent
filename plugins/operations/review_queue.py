"""Durable, read-only review jobs on the existing Desktop queue and Cron tick."""
from datetime import datetime, UTC, timedelta
import hashlib
import json
import time
import uuid
from .store import encoded
from .policy import now_iso
from .execution import comment_receipts


def is_review_notice(event):
    # Old topic databases and cached projections may also contain site receipts.
    return isinstance(event.get("action_id"), str) and bool(event["action_id"])


def fingerprint(result):
    return hashlib.sha256(encoded(result).encode()).hexdigest()


def load(db, identity):
    row = db.execute('SELECT data FROM objects WHERE id=?', ('tracking:' + identity,)).fetchone()
    return json.loads(row[0]) if row else {}


def save(db, identity, data):
    db.execute("INSERT INTO objects VALUES (?, 'publication_tracking', ?, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
               ('tracking:' + identity, encoded(data), now_iso()))


def schedule(db, identity, result, *, initial=False, now=None):
    now = now or datetime.now(UTC)
    previous = {} if initial else load(db, identity)
    attempts = previous.get('attempts', 0) + (0 if initial else 1)
    observation = result.get('last_check', result)
    publication = observation.get('publication', {})
    reason = 'network' if observation.get('error') else 'unconfirmed'
    if publication.get('platform') == 'reviewing' and not observation.get('error'):
        reason = 'reviewing'
    if publication.get('content') == 'mismatch' or publication.get('platform') == 'rejected':
        reason = 'mismatch' if publication.get('content') == 'mismatch' else 'rejected'
    done = result.get('state') in {'published', 'confirmed', 'failed'}
    first = previous.get('started_at') or now.isoformat()
    overdue = (now - datetime.fromisoformat(first)).total_seconds() > 7 * 86400
    attention = reason in {'mismatch', 'rejected'} or overdue or (attempts >= 8 and reason != 'reviewing')
    minutes = min(60, (15 if reason == 'reviewing' else 2 if reason == 'network' else 5) * 2 ** min(attempts, 5))
    state = 'done' if done else 'needs_attention' if attention else 'active'
    data = {**previous, 'action_id': identity, 'attempts': attempts, 'reason': reason, 'state': state,
            'started_at': first, 'checked_at': now.isoformat(),
            'next_check_at': (now + timedelta(minutes=0 if initial else minutes)).isoformat() if state == 'active' else None}
    old_status = previous.get('platform')
    status = result.get('publication', {}).get('platform')
    data['platform'] = status
    save(db, identity, data)
    if status in {'published', 'rejected'} and status != old_status:
        event = {'action_id': identity, 'platform': status, 'at': now.isoformat()}
        db.execute("INSERT INTO events(at,kind,data) VALUES (?, 'publication_notice', ?)", (now.isoformat(), encoded(event)))
    return data


def _comment_baseline(db, row, current, force):
    if current.get("reason") == "evidence_conflict":
        if force:
            raise ValueError("评论编号冲突，请人工核对原帖")
        return None
    comment = comment_receipts.baseline(db, row)
    if comment:
        return comment
    if force:
        raise ValueError("缺少提交前的评论编号，请人工核对原帖")
    save(db, row["id"], {**current, "action_id": row["id"], "state": "needs_attention",
                         "reason": "missing_baseline", "next_check_at": None})
    return None


def retire_stale(store, db, command):
    """A verification never opened in the browser cannot prove even a timeout."""
    from .web_control import interruption

    if command["state"] != "queued":
        return False
    payload = json.loads(command["payload"])
    stopped = interruption(store, db, payload)
    if not stopped:
        return False
    reason, code = stopped
    result = {"state": "blocked", "error_code": code, "error": reason,
              "submitted": False, "dispatch_state": "not_started"}
    db.execute("UPDATE commands SET state='done',result=? WHERE id=?", (encoded(result), command["id"]))
    identity = payload.get("verification_action_id")
    if identity:
        tracking = load(db, identity)
        if tracking.get("command_id") == command["id"] and tracking.get("state") == "queued":
            save(db, identity, {**tracking, "state": "needs_attention", "next_check_at": None})
    return True


def _existing(store, db, identity, manual, revision, force):
    from .web_control import release_for_task

    command = db.execute("SELECT * FROM commands WHERE kind='verify' AND state IN ('queued','running') "
                         "AND json_extract(payload,'$.verification_action_id')=? "
                         "AND (?=0 OR (json_extract(payload,'$.after_manual_decision')=1 "
                         "AND json_extract(payload,'$.verification_revision')=?))",
                         (identity, manual, revision)).fetchone()
    if not command or retire_stale(store, db, command):
        return None
    if force:
        release_for_task(store, db)
    return command["id"]


def queue(db, row, version, *, store, now=None, force=False, from_receipt=False):
    from . import phone_control
    from .web_control import scope_account

    now = now or datetime.now(UTC)
    identity = row['id']
    if row["kind"]=="dm" and not force:
        # Reading private conversations requires a new operator gesture.
        return None
    from .review_recovery import reconcile
    if reconcile(db, identity):
        row = db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone()
    if store.workspace and phone_control.held(db, scope_account(store, db)):
        if force:
            raise ValueError(phone_control.BLOCKED)
        return None
    manual = row['kind'] == 'publish' and row['state'] == 'confirmed_not_published'
    if manual and not force:
        return None
    revision = fingerprint(json.loads(row['result']))
    existing = _existing(store, db, identity, manual, revision, force)
    if existing:
        return existing
    current = load(db, identity)
    from .publication_status import unlocated_publication
    if not force and unlocated_publication(db, identity):
        return None
    from .publication_precheck import conclude
    if conclude(db, row):
        from .workspace_execution import sync_actions
        sync_actions(store, db)
        return None
    if not force and current:
        if current['state'] != 'active' or datetime.fromisoformat(current['next_check_at']) > now:
            return None
    if not manual and row['state'] not in {'submitted', 'unknown'}:
        raise ValueError('只有待核对的提交可发起只读检查')
    comment = None
    if row["kind"] == "comment":
        comment = _comment_baseline(db, row, current, force)
        if not comment:
            return None
    result = json.loads(row['result'])
    baseline = result.get('baseline')
    if not baseline:
        event = db.execute("SELECT data FROM events WHERE kind='browser_step' AND json_extract(data,'$.action_id')=? "
                           "AND json_extract(data,'$.name')='baseline' AND json_extract(data,'$.phase')='completed' ORDER BY id DESC LIMIT 1", (identity,)).fetchone()
        baseline = json.loads(event[0]).get('result') if event else None
    if not from_receipt:
        from .web_control import release_for_task
        release_for_task(store, db)
    command = uuid.uuid4().hex
    payload = {**json.loads(row['data']), 'policy_version': version, 'result_url': result.get('url'),
               'previous_result': result, 'baseline': baseline, 'verification_action_id': identity,
               'verification_revision': revision}
    if comment:
        payload["comment_baseline"] = comment
    if row["kind"]=="dm":
        from .direct_messages import check_readback
        check_readback(store,db,payload)
        payload["operator_dm"]="verify"
    if manual:
        payload['after_manual_decision'] = True
    db.execute("INSERT INTO commands VALUES (?,NULL,'verify',?,'queued',NULL,?,'{}')",
               (command, encoded(phone_control.stamp(store, db, payload)), time.time() + 180))
    save(db, identity, {**current, 'action_id': identity, 'state': 'queued', 'command_id': command,
                       'attempts': current.get('attempts', 0), 'started_at': current.get('started_at', now.isoformat()),
                       'next_check_at': now.isoformat(), 'reason': current.get('reason', 'unconfirmed')})
    return command


def accept(db, command, result, *, recovered_at=None):
    from .publication_observations import merge, previous_facts
    payload = json.loads(command['payload'])
    identity = payload.get('verification_action_id')
    if not identity:
        return
    row = db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone()
    manual = bool(row and row['kind'] == 'publish' and row['state'] == 'confirmed_not_published' and payload.get('after_manual_decision'))
    if not row or (row['state'] not in {'submitted', 'unknown'} and not manual):
        return  # A later human decision always wins over an in-flight read.
    tracking = load(db, identity)
    if tracking.get('command_id') != command['id']:
        return
    if not recovered_at and fingerprint(json.loads(row['result'])) != payload.get('verification_revision'):
        if tracking.get('state') in ('queued', 'checking'):
            save(db, identity, {**tracking, 'state': 'needs_attention', 'next_check_at': None})
        return
    if manual:
        from .manual_publication_check import finish
        finish(db, row, result, tracking)
        return
    if row["kind"] == "comment":
        comment_receipts.review(db, row, tracking, result, recovered_at or now_iso())
        return
    previous = previous_facts(db, row)
    if not result.get('error') and result.get('state') in {'submitted', 'published', 'confirmed'}:
        previous = {k: v for k, v in previous.items() if k not in {'error', 'error_code'}}
    checked_at = recovered_at or now_iso()
    merged = merge(previous, result, checked_at)
    if merged.get('state') not in {'published', 'confirmed', 'submitted', 'unknown'}:
        merged['state'] = row['state']
    observed = result.get('publication') or {}
    if (not result.get('error') and result.get('evidence') and result.get('note_id')
            and observed == {'execution': 'verified', 'platform': 'rejected', 'content': 'matched'}):
        last = db.execute("SELECT id FROM commands WHERE kind='publish' AND action_id=? ORDER BY rowid DESC LIMIT 1",
                          (identity,)).fetchone()
        if last:
            merged.update(state='failed', rejected_command_id=last['id'], error_code='PLATFORM_REJECTED')
    merged.update(verified_at=checked_at, verified_by='page')
    db.execute('UPDATE actions SET state=?,result=? WHERE id=?', (merged['state'], encoded(merged), identity))
    if row["kind"]=="dm":
        save(db,identity,{**tracking,"state":"done" if merged["state"]=="confirmed" else "needs_attention","next_check_at":None})
    else:
        schedule(db, identity, merged, now=datetime.fromisoformat(checked_at))
        if row['kind'] == 'publish' and merged['state'] == 'published':
            return identity


def request_check(store, identity):
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('动作不存在')
        cfg = db.execute('SELECT * FROM settings WHERE id=1').fetchone()
        policy = json.loads(cfg['data'])
        if not policy['enabled'] or policy['paused']:
            raise ValueError('请先结束人工接管并恢复运营规则，再核对')
        action = json.loads(row['data'])
        if policy['account_id'] and action['account_id'] != policy['account_id']:
            raise ValueError('当前配置账号与动作不匹配')
        return {'command_id': queue(db, row, cfg['version'], force=True, store=store)}


def disconnected(db, command, payload):
    """Stop only the pending verification. A lost window is not a platform observation."""
    identity = payload.get("verification_action_id")
    if not identity:
        return
    tracking = load(db, identity)
    if tracking.get("command_id") == command and tracking.get("state") in ("queued", "checking"):
        save(db, identity, {**tracking, "state": "needs_attention", "reason": "window_lost", "next_check_at": None})


def mark_running(db, command):
    identity = json.loads(command['payload']).get('verification_action_id')
    if identity:
        current = load(db, identity)
        save(db, identity, {**current, 'state': 'checking'})

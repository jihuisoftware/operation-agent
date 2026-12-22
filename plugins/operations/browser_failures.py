"""Isolate pre-submit failures from subsequent tasks and retain uncertain action guards."""
import json
from .execution import layout_holds

from .policy import now_iso
from .run_scope import annotate

CODES = {'PAGE_NOT_READY', 'PAGE_UNAVAILABLE', 'CAPABILITY_UNAVAILABLE', 'CONTROL_PAUSED'}
LEGACY_TIMEOUT = '等待网页就绪超时，未执行后续提交'


def comment_outcome(result):
    """Keep the durable receipt intact, but let the batch move to a different note."""
    from .publication_attempts import unsent_receipt

    if result.get("state") in ("unknown", "submitted"):
        return result
    if result.get("state") != "blocked" or not unsent_receipt(result):
        return None
    if layout_holds.comment_only(result):
        return {"state": "skipped", "reason": "发送控件无法确认，未发送评论"}
    if result.get("error_code") == "COMMENT_CONTEXT_CHANGED":
        return {"state": "skipped", "reason": "目标笔记内容或评论状态已变化，未发送评论"}
    if result.get("error_code") == "COMMENT_EDITOR_NOT_OPEN":
        return {"state": "skipped", "reason": "评论框未展开，未同时看到发送和取消按钮，未填写评论"}
    if result.get("error_code") == "COMMENT_DRAFT_PRESENT":
        return {"state": "skipped", "reason": "评论框已有草稿，未覆盖或发送"}
    if result.get("error_code") in ("PAGE_NOT_READY", "PAGE_UNAVAILABLE"):
        return {"state": "skipped", "reason": "目标笔记或评论区不可用，未发送评论"}
    return None


def retryable(db, command, result):
    if result.get('state') != 'blocked' or result.get("error_code") in layout_holds.DRIFT.values():
        return False
    structured = result.get('submitted') is False and result.get('dispatch_state') != 'submission_started' and (
        result.get('error_code') in CODES or result.get('dispatch_state') in {'not_started', 'read_only'})
    legacy = (result.get('submitted') is not True and result.get('dispatch_state') != 'submission_started'
              and str(result.get('error', '')).rstrip('。 .').endswith(LEGACY_TIMEOUT))
    if not structured and not legacy:
        return False
    if command['kind'] in {'inbox', 'account'}:
        return True
    if command['kind'] not in {'interact', 'publish'}:
        return False
    steps = [json.loads(row[0]) for row in db.execute(
        "SELECT data FROM objects WHERE kind='browser_step' AND json_extract(data,'$.command_id')=?", (command['id'],))]
    if any(row['name'] in {'submit', 'submit_interaction'} and row['phase'] == 'started' for row in steps):
        return False
    return structured or any(row['name'] in {'prepare_interaction', 'open_editor', 'upload', 'fill'} and row['phase'] == 'failed' for row in steps)


def should_pause(db, command, result):
    from .execution_pause import CODES
    if result.get("error_code") in layout_holds.DRIFT.values():
        kind = json.loads(command["payload"]).get("kind", command["kind"])
        if kind == "comment" and layout_holds.comment_only(result):
            return False
        return (command["kind"] in ("interact", "publish") and command["action_id"]
                and result["error_code"] == layout_holds.DRIFT.get(kind)
                and result.get("state") in ("blocked", "unknown"))
    if result.get('error_code') in CODES:
        return False
    return result.get('state') == 'blocked' and command['kind'] not in {'account', 'verify'} and not retryable(db, command, result)


def active_block(store, db, kind, version):
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    if layout_holds.warning(db, kind):
        return True
    rows = db.execute("SELECT id,data FROM objects WHERE kind='block' AND json_extract(data,'$.kind')=? AND json_extract(data,'$.version')=?", (kind, version)).fetchall()
    blocked = False
    for row in rows:
        block = json.loads(row['data'])
        commands = db.execute("SELECT * FROM commands WHERE state='done' AND json_extract(payload,'$.kind')=? "
                              "AND json_extract(payload,'$.policy_version')=? AND json_extract(result,'$.error')=?", (kind, version, block.get('error'))).fetchall()
        if not commands or not all(retryable(db, command, json.loads(command['result'])) for command in commands):
            blocked = True
            continue
        block.update(recovered_at=now_iso(), recovery_reason='就绪失败发生于提交前，允许新的显式尝试')
        db.execute("UPDATE objects SET kind='block_recovered',data=? WHERE id=?", (json.dumps(block, ensure_ascii=False), row['id']))
        data = annotate(store, {'kind': kind, 'version': version, 'block_id': row['id'], 'reason': block['recovery_reason']})
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,'capability_recovered',?)", (now_iso(), json.dumps(data, ensure_ascii=False)))
    return blocked

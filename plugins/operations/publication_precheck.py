"""Identify a completed local validation failure that preceded the actual publish control."""
import json

from .publication_attempts import command_unsent

UPLOAD_ERRORS = {'图片尚未完成上传或处理', '图片尚未完成上传', '尚未核对全部图片缩略图'}


def stopped_before_click(db, row):
    if row['kind'] != 'publish':
        return None
    commands = db.execute("SELECT rowid,* FROM commands WHERE action_id=? AND kind='publish' ORDER BY rowid",
                          (row['id'],)).fetchall()
    if not commands or commands[-1]['state'] != 'done':
        return None
    if not precheck_failed(db, commands[-1]):
        return None
    if len(commands) > 1:
        from .publication_attempts import manually_cleared
        conclusions = db.execute("SELECT data FROM objects WHERE kind='manual_conclusion' AND json_extract(data,'$.action_id')=? "
                                 "ORDER BY rowid DESC LIMIT 1", (row['id'],)).fetchone()
        history = {'created': row['created'], 'result': json.dumps({'manual_verification': json.loads(conclusions[0]) if conclusions else {}})}
        if any(not command_unsent(db, cmd) and not precheck_failed(db, cmd) and not manually_cleared(db, history, cmd, commands) for cmd in commands[:-1]):
            return None
    return commands[-1]['id']


def precheck_failed(db, command):
    if command['state'] != 'done':
        return False
    receipt = json.loads(command['result'])
    if receipt.get('error_code') == 'UPLOAD_NOT_READY' and receipt.get('submitted') is False:
        return True
    error = receipt.get('error', '')
    if error not in UPLOAD_ERRORS:
        return False
    # Older workers marked dispatch started just before running commit-post's
    # synchronous validation. Match its sole failed trace, not a network error.
    steps = db.execute("SELECT json_extract(data,'$.phase'),json_extract(data,'$.sequence'),json_extract(data,'$.error') "
                       "FROM objects WHERE kind='browser_step' AND json_extract(data,'$.command_id')=? "
                       "AND json_extract(data,'$.name')='submit' ORDER BY rowid", (command['id'],)).fetchall()
    return (len(steps) == 2 and steps[0][0] == 'started' and steps[1][0] == 'failed'
            and steps[0][1] == steps[1][1] and steps[1][2] in (error, 'Error: ' + error))


def conclude(db, row):
    if row['state'] != 'unknown' or row['kind'] != 'publish':
        return False
    result = json.loads(row['result'])
    facts = result.get('publication') or {}
    if facts.get('platform') in ('published','reviewing') or facts.get('execution') == 'verified':
        return False
    command = stopped_before_click(db, row)
    code = 'UPLOAD_NOT_READY'
    message = '发布前图片校验未通过，本次未点击发布'
    if not command:
        from .publication_attempts import submission_evidence, unsent_receipt
        commands = db.execute("SELECT * FROM commands WHERE action_id=? AND kind='publish'", (row['id'],)).fetchall()
        if (submission_evidence(result) or not commands
                or not all(command_unsent(db, item) for item in commands)
                or not any(unsent_receipt(json.loads(item['result'])) for item in commands)):
            return False
        code = 'NOT_SUBMITTED'
        message = '执行回执确认发布前已停止，本次未提交'
    from .policy import now_iso
    from .review_queue import schedule
    from .store import encoded
    result.update(state='failed', error=message, evidence=message, submitted=False, dispatch_state='not_started',
                  error_code=code, verified_at=now_iso(), verified_by='execution_trace',
                  publication={'execution':'not_submitted','platform':'unknown','content':'unknown'})
    result['last_check'] = {'at':result['verified_at'], 'state':'failed', 'error_code':'UPLOAD_NOT_READY',
                            'publication':result['publication'], 'evidence':message}
    db.execute("UPDATE actions SET state='failed',result=? WHERE id=?", (encoded(result), row['id']))
    schedule(db, row['id'], result)
    return True

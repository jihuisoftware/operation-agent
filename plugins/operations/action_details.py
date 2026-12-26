"""Operator-facing reasons and suggested recovery actions from durable facts."""
import json
from .review_queue import load
from .execution import lost_window


def issue(row):
    from .browser_failures import comment_outcome

    result = json.loads(row['result']) if isinstance(row['result'], str) else row['result']
    status = result.get('publication', {})
    error = str(result.get('error', ''))
    kind = row['kind'] if 'kind' in row.keys() else ('publish' if status else None)
    if kind == "comment" and row["state"] == "blocked":
        outcome = comment_outcome(result)
        if outcome and outcome["state"] == "skipped":
            return {"kind": "not_executed", "title": "已跳过这篇笔记", "help": outcome["reason"]}
    if kind == "comment" and row["state"] == "confirmed" and result.get("note_id"):
        title = "原评论已核对，迟到回执已归档" if result.get("late_receipt") else "原评论已核对"
        detail = f"评论 {result['comment_id']}" if result.get("comment_id") else "账号和评论正文一致"
        return {"kind": "resolved", "title": title,
                "help": f"原帖 {result['note_id']} · {detail}。无需再次提交。"}
    if kind == 'publish':
        conclusion = publication_conclusion(row['state'], result)
        if conclusion:
            return conclusion
    if row['state'] in {'published', 'confirmed', 'cancelled', 'confirmed_not_published'}:
        return {'kind': 'resolved', 'title': '处理完成', 'help': '可查看原始回执与人工核对历史。'}
    if result.get('error_code') == 'COMMAND_EXPIRED' and result.get('submitted') is False:
        # Nothing reached the platform: the receipt proves the desktop never started (or only
        # read), so this is not a pending verification and must not read as one.
        publish = kind == 'publish'
        if result.get('dispatch_state') == 'read_only':
            return {'kind': 'not_executed', 'title': '本次读取中断，未提交',
                    'help': '网页读取中断，没有任何提交；' + ('可直接重新发布。' if publish else '可重新发起该动作。')}
        return {'kind': 'not_executed', 'title': '本次未执行，可直接重新发布' if publish else '本次未执行',
                'help': '桌面没有接收任务，网页一次也没打开，没有任何提交；'
                        + ('恢复执行窗口后可直接重新发布。' if publish else '可重新发起该动作。')}
    if status.get('content') == 'mismatch':
        return {'kind': 'mismatch', 'title': '内容不一致', 'help': '对比最终稿与页面核对结果，确认差异后再人工处理；不会自动重发。'}
    if status.get('platform') == 'rejected':
        return {'kind': 'rejected', 'title': '审核未通过', 'help': '查看平台原因；修改稿件会产生新版本，原笔记不会自动删除或重发。'}
    if result.get('verification_stale'):
        return {'kind': 'pending', 'title': '本次检查未完成，已保留此前核对结果',
                'help': '页面未加载或网络异常不会清空已有证据；可以再次只读核对，也可核对原稿后保存人工结论。新内容的独立发布不受影响。'}
    if status.get('platform') == 'reviewing':
        return {'kind': 'reviewing', 'title': '等待平台审核', 'help': '后台将继续只读检查，也可立即核对。'}
    if status.get('platform') == 'published' and status.get('content') != 'matched':
        return {'kind': 'content_check', 'title': '平台已发布，内容仍待核对',
                'help': '平台发布状态已确认；内容或图片尚未完成一致性核对，可继续只读核对或查看证据后人工确认。不会重新发布。'}
    if any(word in error for word in ('登录', '扫码', '账号', '验证')):
        return {'kind': 'login', 'title': '需要检查登录', 'help': '进入账号登录完成处理，再恢复运营规则并核对原动作。'}
    if 'upload' in error or '上传' in error:
        return {'kind': 'upload', 'title': '图片上传未完成', 'help': '检查素材与网络；先确认未提交成功，再选择重新执行。'}
    if status.get('content') == 'incomplete':
        return {'kind': 'images', 'title': '内容核对不完整', 'help': '展开最终稿与内容对比，查看未通过的原因并核对原图与平台图。'}
    return {'kind': 'pending', 'title': '等待核对结果', 'help': '结果不明时只检查原动作，不重新发布。'}


def publication_conclusion(state, result):
    if state == 'queued':
        return {'kind': 'queued', 'title': '等待桌面执行器领取', 'help': '本次发布已排队，领取后会更新执行状态。'}
    if state == 'executing':
        return {'kind': 'executing', 'title': '正在执行本次发布', 'help': '可在网页执行步骤中查看当前进度。'}
    if state == 'published':
        return {'kind': 'resolved', 'title': '核对结果：已发布', 'help': (result.get('manual_verification') or {}).get('evidence') or result.get('evidence') or '已确认发布成功。'}
    if state == 'confirmed_not_published':
        return {'kind': 'resolved', 'title': '核对结果：确认发布失败', 'help': '已归入失败记录，可手动重新发布。'}
    if state == 'failed':
        reason = ('平台审核未通过' if result.get('error_code') == 'PLATFORM_REJECTED'
                  else result.get('error') or result.get('evidence') or '请查看执行回执。')
        return {'kind': 'failed', 'title': '发布失败', 'help': reason}
    check = result.get('last_check') or {}
    if check.get('error_code') == 'PUBLICATION_NOT_VISIBLE' and not result.get('verification_stale'):
        return {'kind': 'pending', 'title': '核对已结束：未找到目标笔记', 'help':
                '可再次核对，或在确认平台结果后保存人工结论。'}
    return None


def comment_issue(tracking, available):
    if tracking.get("evidence_conflict"):
        first, second = tracking["evidence_conflict"]
        return {"kind": "mismatch", "title": "评论回执冲突",
                "help": f"同一次发送收到评论编号 {first} 和 {second}。请人工核对原帖，系统已停止自动核对和发送。"}
    if not available:
        return {"kind": "pending", "title": "请人工核对原帖", "help": "缺少提交前的评论编号，无法判断是否新增。请勿重复发送。"}
    candidate = tracking.get("comment_candidate")
    if candidate:
        return {"kind": "pending", "title": "发现相同内容，请人工核对",
                "help": f"原帖 {candidate['note_id']} · 评论 {candidate['comment_id']}。可能是此前的评论，不能据此确认本次发送。"}
    if tracking.get("preexisting_id"):
        return {"kind": "pending", "title": "只找到已有评论",
                "help": f"评论 {tracking['preexisting_id']} 在发送前已存在，无法确认本次结果。请核对原帖，勿重复发送。"}
    if tracking.get("state") == "needs_attention":
        return {"kind": "pending", "title": "暂未核对到唯一评论", "help": "未能确认发送结果，请人工查看原帖。不会重新发送。"}
    return {"kind": "pending", "title": "等待核对原评论", "help": "只读查找原帖下当前账号的同文评论，不会重新发送。"}


def disconnected_review(row, tracking, can_check_comment, explanation):
    if (tracking.get("state") != "needs_attention" or tracking.get("reason") != "window_lost"
            or row["state"] not in {"submitted", "unknown"}):
        return explanation
    if row["kind"] == "comment" and (not can_check_comment or tracking.get("evidence_conflict")):
        return {**explanation, "help": "核对窗口已断开。" + explanation["help"]}
    return {"kind": "pending", "title": "只读核对中断",
            "help": "原窗口已断开，未取得新结果。请选择「立即核对（不重发）」或人工核对原记录，切勿重复提交。"}


def detail(store, identity):
    from .execution.layout_holds import review, warning
    from .execution.publication_metrics import view as web_metrics
    from .execution.comment_receipts import baseline
    from .execution.writes import history as write_history
    from .publication_snapshot import read
    from .review_recovery import reconcile
    with store.connection() as db:
        reconcile(db, identity)
        row = db.execute('SELECT * FROM actions WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('动作不存在')
        if row["kind"] == "dm":
            raise ValueError("请在私信页核对原会话")
        history = [json.loads(r[0]) for r in db.execute("SELECT data FROM objects WHERE kind='manual_conclusion' AND json_extract(data,'$.action_id')=? ORDER BY created", (identity,))]
        tracking = load(db, identity)
        pending_comment = row["kind"] == "comment" and row["state"] in {"unknown", "submitted"}
        prior = baseline(db, row) if pending_comment else None
        can_check_comment = prior is not None
        if prior and prior.get("preexisting_id"):
            tracking["preexisting_id"] = prior["preexisting_id"]
        attempts = write_history(db, identity)
        lost = lost_window.offer(store, db, row)
        stopped = lost_window.stopped_current(db, row, attempts)
        hold = review(store, db, row)
        publish_pause = warning(db, "publish") if row["kind"] == "publish" else None
        samples = web_metrics(store, db, identity) if row["kind"] == "publish" else None
        from .publication_attempts import retryable
        can_retry = (row['kind'] == 'publish' and not publish_pause and row['state'] != 'confirmed_not_published'
                     and retryable(db, dict(row), operator=True))
    explanation = comment_issue(tracking, can_check_comment) if pending_comment else issue(dict(row))
    explanation = disconnected_review(row, tracking, can_check_comment, explanation)
    if stopped:
        explanation = {"kind": "not_executed", "title": "已在提交前结束准备",
                       "help": "未发放提交许可，原窗口无法再提交本次任务。没有自动重发。"}
    if can_retry and row['state'] in ('submitted', 'unknown'):
        explanation = {'kind': 'failed', 'title': '未发布：未找到目标笔记', 'help': '本次已检查已发布、审核中和未通过列表，可直接重新发布。'}
    if row['kind'] == 'publish' and row['state'] == 'cancelled':
        from .publication_attempts import unsubmitted
        with store.connection() as db:
            last = db.execute("SELECT worker,state,payload,result FROM commands WHERE action_id=? AND kind='publish' ORDER BY rowid DESC LIMIT 1", (identity,)).fetchone()
            if last and last['state'] == 'cancelled' and last['worker'] is None:
                reason = json.loads(last['result']).get('error')
                data = json.loads(last['payload'])
                from .content_release import debug_publication
                if can_retry:
                    reason = '本次命令未派发，可从原稿重新发布。'
                if not reason and debug_publication(data) and not data.get('release_revision', data.get('human_review')):
                    reason = '原调试稿缺少人工审核记录，请在内容页重新送审并排期'
                explanation = {'kind': 'not_executed', 'title': '本次发布已取消，未派发到网页',
                               'help': reason or '执行器未领取本次任务，未进行平台提交。'}
            elif not unsubmitted(db, dict(row)):
                explanation = {'kind': 'pending', 'title': '已取消，但此前提交结果仍需核对', 'help': '取消状态不代表此前一定未提交。请核对原稿后保存人工结论，再决定是否重新发布。'}
    return {'state': row['state'], 'can_retry': can_retry, 'can_check_comment': can_check_comment,
            'issue': explanation, 'tracking': tracking, 'web_metrics': samples, 'lost_window': lost,
            'comment_hold': hold if row['kind'] == 'comment' else None,
            'publish_hold': hold if row['kind'] == 'publish' else None, 'publish_pause': publish_pause,
            'write_attempts': attempts, 'snapshot': read(store, identity) if row["kind"] == "publish" else None,
            'manual_history': history}

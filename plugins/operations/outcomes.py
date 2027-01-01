"""Expected no-op outcomes are distinct from successful work and execution errors."""


class StageSkipped(Exception):
    """A stage cannot produce an output under the current conditions."""


class DecisionChanged(StageSkipped):
    """The current plan was preserved because its evidence changed mid-session."""


def _comment_summary(receipts):
    skipped = [r["reason"] for r in receipts if isinstance(r, dict) and r.get("state") == "skipped"]
    confirmed = sum(1 for r in receipts if isinstance(r, dict) and r.get("state") == "confirmed" and r.get("evidence"))
    pending = sum(isinstance(r, dict) for r in receipts) - confirmed - len(skipped)
    detail = f"主动评论已确认 {confirmed} 条，跳过 {len(receipts) - confirmed - pending} 条"
    if skipped:
        detail += "（" + "；".join(dict.fromkeys(skipped)) + "）"
    if pending:
        return "needs_attention", f"{detail}，另有 {pending} 条待核对，请查看原评论记录，勿重复发送"
    return ("completed" if confirmed else "skipped"), detail


def describe(stage, result):
    from .publication_status import normalize
    if stage == 'report' and isinstance(result, dict) and result.get('id'):
        return 'completed', '运营日报已保存'
    if stage == 'publish' and isinstance(result, dict):
        result = normalize(result)
    if stage == 'research' and isinstance(result, dict):
        if result.get('succeeded'):
            return 'completed', result['detail']
        if result['failed'] or result['search_errors'] or result.get('agent_error'):
            return 'needs_attention', result['detail']
        return ('completed' if result.get('usable') else 'skipped'), result['detail']
    if stage in {"analytics", "industry", "topics"} and isinstance(result, dict):
        return result["state"], result["detail"]
    if stage == 'organize' and isinstance(result, dict):
        return ('needs_attention' if result['pending'] or result.get('format_incomplete') else 'completed'), result['detail']
    if stage in ("dm", "follow") and isinstance(result, dict) and result.get("inbox_detail"):
        return "needs_attention", result["inbox_detail"]
    if stage in {"publish", "comments", "dm", "follow"}:
        receipts = result if isinstance(result, list) else [result]
        if stage == "comments" and isinstance(result, list):
            return _comment_summary(receipts)
        pending = [r for r in receipts if isinstance(r, dict) and (
            r.get("state") not in {"confirmed", "published"} or not r.get("evidence"))]
        if pending:
            if stage == 'publish':
                from .publication_status import summary
                return 'needs_attention', '；'.join(summary(receipt) for receipt in pending)
            return "needs_attention", "已提交待核对或结果未知，尚不能计为成功：" + str(pending)
    if stage == "content" and isinstance(result, dict) and result.get("content_id"):
        writing = {'reused':'复用原稿','resumed_outline':'从提纲续写','generated':'生成新稿',
                   'local_brief':'按创作卡生成轻量短帖'}.get(result.get('writing_state'), '草稿生成完成')
        if result.get('draft_mode') == 'new_variant':
            writing = '同题另写 · ' + writing
        passed = '已通过成稿检查，等待人工审核' if result.get('requires_human_review') else '已通过检查，可供发布'
        detail = writing + '。' + (passed if result.get('ready') else '发布前仍需完善')
        if result.get("missing"):
            detail += "；" + "；".join(result["missing"])
        if result.get("reason"):
            detail += "\n自动检查：" + str(result["reason"])
        if result.get('revision_count'):
            detail += f"\n已尝试自动修订 {result['revision_count']} 轮（最多2轮）"
        return 'completed', detail
    return "completed", str(result or "完成")

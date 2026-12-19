"""Business stages, with irreversible actions going through the durable Desktop queue."""
import threading
import time

from .model import generate
from .collection import collect
from .source_library import available_sources
from .outcomes import StageSkipped


def browser(store, kind, payload, action_id=None):
    if payload.get("kind") == "dm" and not (kind=="inbox" and payload.get("operator_dm")=="receive"):
        raise ValueError("互动仅处理平台通知")
    from .execution_pause import guard, ExecutionPaused, CODES, pause
    if not payload.get('resume_probe'):
        guard(store, web=kind not in {'account', 'verify'})
    store.renew()
    store.progress("等待桌面网页执行", {"operation": kind, "action_id": action_id, "target": payload.get("target")})
    command_id = store.enqueue(kind, payload, action_id)
    from .browser_timing import workflow_deadline
    deadline = None
    admitted = False
    while deadline is None or time.monotonic() < deadline:
        store.renew()
        command = store.command(command_id)
        if deadline is None or (command['worker'] and not admitted):
            deadline = workflow_deadline(command['expires'], time.time(), time.monotonic())
            admitted = bool(command['worker'])
        result = command["result"]
        if result.get("error_code") in CODES:
            # Expiry and acknowledgement already recorded the owning command's
            # interruption. Replaying it here could overwrite a newer failure.
            if not result.get("cause_command_id"):
                pause(store, {**result, "cause_command_id": command_id})
            raise ExecutionPaused(result)
        if command["state"] == "done":
            if result.get("error"):
                raise ValueError(result["error"])
            if payload.get("readonly_inventory") == "xiaohongshu_collection":
                # Keep signed navigation links and raw note text out of general task progress.
                from .execution.observations import confirmed
                result = {**result, "_collection": confirmed(store, command_id, result)}
                receipt = {"operation": payload.get("operation")}
                if isinstance(result.get("urls"), list):
                    receipt["count"] = len(result["urls"])
            else:
                receipt = {"count": len(result.get("items", []))} if payload.get("kind") == "dm" else result
            store.progress("已收到桌面执行回执", {"operation": kind, "action_id": action_id, "result": receipt})
            return result
        if command["state"] in {"cancelled", "unknown"}:
            raise ValueError("桌面执行中断或结果不明，请核对后处理")
        if not payload.get('resume_probe') and kind != 'verify':
            guard(store, web=True)
        threading.Event().wait(0.5)
    result = {'error_code': 'BROWSER_UNAVAILABLE', 'error': '桌面没有按时返回结果，请检查执行窗口后手动继续', 'interruption_scope': 'batch'}
    pause(store, result)
    raise ExecutionPaused(result)


def research(store, policy, day, version):
    stats = collect(store, policy, day)
    sources = available_sources(store, policy, day)
    if not sources:
        raise StageSkipped("未取得可用来源，请查看来源失败记录及检索配置")
    stats['usable'] = len(sources)
    stats['detail'] = (f"读取成功 {stats['succeeded']} 条（新资料 {stats['new']}、正文重复 {stats['duplicate_content']}）；"
                       f"失败 {stats['failed']}、已采集跳过 {stats['already_read']}、未尝试 {stats['not_attempted']}；"
                       f"可用去重素材 {len(sources)} 条。选题为独立模块，未在本步骤执行")
    if stats.get('failure_reasons'):
        stats['detail'] += '；' + '；'.join(stats['failure_reasons'])
    return stats


def analytics(store, policy, day, version):
    from .analytics import analyze
    return analyze(store, policy, day, version)


def industry(store, policy, day, version):
    from .industry import analyze
    return analyze(store, policy, day, version)


def topics(store, policy, day, version):
    from .topics import generate_topics
    return generate_topics(store, policy, day, version)


def organize(store, policy, day, version):
    from .organization import organize as organize_sources
    return organize_sources(store, policy, day, version)


def produce(store, policy, day, version):
    from .content import produce_content
    return produce_content(store, policy, day, version)


def resolve_account(store, policy):
    if policy["account_id"]:
        return policy["account_id"]
    identity = browser(store, "account", {})
    account = identity.get("account_id")
    if not isinstance(account, str) or not account.strip():
        raise ValueError("未识别到登录账号，请在内嵌网页扫码登录后重新执行")
    store.event("account_selected", {"account_id": account, "source": "live_page"})
    return account


def publish(store, policy, day, version, *, content_id=None):
    from .content import content_digest
    from .content_release import validate
    from .publication_plan import choose
    content, release = choose(store, policy, day, content_id)
    validate(store, content)
    action = {"kind": "publish", "account_id": release['account_id'], "target": content_digest(content),
              "content": content, "release_revision": release['revision']}
    identity = store.reserve_action(action, version, day)
    if not identity:
        raise StageSkipped("本次发布尝试已有记录，请查看原任务状态；不会重复派发")
    result = browser(store, "publish", action, identity)
    if getattr(store, 'debug_id', None):
        from .publication_plan import finish_release
        from .outcomes import describe
        state, detail = describe('publish', result)
        finish_release(store, release, state, detail, store.current_run_id)
    return result


def interact(store, policy, day, version, *, kinds=("comment",)):
    from .notification_intake import scheduled,receive_selected
    from .message_review import prepare_notifications
    from .debug_authorization import action_limit, allowed
    from .comment_generation import generate_proposals
    from .interaction_intake import inventory

    if kinds == ("dm",):
        return scheduled(store, policy, day, version)
    if kinds == ("reply",):
        return scheduled(store, policy, day, version, sources=("reply",))
    if kinds == ("follow",):
        if not policy["modules"]["dm"]:
            return scheduled(store, policy, day, version, sources=("follow",))
        return prepare_notifications(store, policy, day, version, sources=("follow",))
    if "comment" in kinds and "reply" in kinds:
        try:
            receive_selected(store,policy,version,("reply","follow"))
        except ValueError as exc:
            raise ValueError(f"收件未完成，暂不提交评论：{exc}") from exc
    kinds = ["comment"] if "comment" in kinds and allowed(store, policy, "comment") else []
    account = resolve_account(store, policy) if kinds else ""
    results = []
    errors = []
    for kind in kinds:
        store.progress('处理阶段：检查主动评论候选')
        try:
            items = inventory(store, policy, day, kind, account)
        except ValueError as exc:
            store.event('interaction_error', {'day': day, 'kind': kind, 'error': str(exc)})
            errors.append(str(exc))
            continue
        candidates = items['items'][:30]
        candidates = [{**item, 'inventory_url': items.get('url')} for item in candidates]
        from .workspace_inbox import candidates as owned_candidates
        candidates = owned_candidates(store, kind, candidates)
        if not candidates:
            continue
        proposals = generate_proposals(store, policy, day, kind, candidates, account=account)
        by_id = {item["id"]: item for item in candidates}
        chosen = {p.get("id") for p in proposals.get("actions", [])}
        for item in candidates:
            store.put("inbox", {**item, "account_id": account, "day": day, "kind": kind, "state": "proposed" if item["id"] in chosen else "needs_review"}, f"{account}:{kind}:{item['id']}")
        for proposal in proposals.get("actions", [])[:action_limit(store, policy, kind)]:
            try:
                outcome = _interaction(store, policy, day, version, kind, proposal, by_id, account)
                results.append(outcome)
            except ValueError as exc:
                store.event("interaction_error", {"day": day, "error": str(exc), "kind": kind})
                errors.append(str(exc))
    if errors:
        raise ValueError(f"互动存在异常（已记录 {len(results)} 条结果）：" + "；".join(dict.fromkeys(errors)))
    if not results:
        raise StageSkipped("没有可执行的互动；已检查候选，需人工处理的项目见待处理记录" if kinds else "互动动作未授权")
    return results


def _interaction(store, policy, day, version, kind, proposal, candidates, account):
    from .policy import interaction_copy
    item = candidates.get(proposal.get("id"))
    if not item:
        raise ValueError("互动对象不在当前网页候选列表")
    text, knowledge = interaction_copy(kind, proposal, policy["knowledge"])
    if kind == "follow":
        from .policy import _permit_follow
        reason = _permit_follow(policy, {"item": item})
        if reason:
            raise ValueError(reason)
    action = {"kind": kind, "account_id": account, "target": item["id"],
              "item": item, "text": text, "inbound": item.get("inbound", False),
              "knowledge_ids": knowledge, "reason": proposal.get("reason", "")}
    if kind == 'comment':
        action.update(inventory_url=item.get('inventory_url'), keywords=policy['keywords'])
    identity = store.reserve_action(action, version, day)
    return browser(store, "interact", action, identity) if identity else "已处理，跳过"

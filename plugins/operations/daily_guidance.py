"""Read-only next actions for a topic's daily progress view."""
from .manual import LABELS


def model_limit_reason(usage):
    for label, used, limit in (("主题", usage["model"], usage["model_limit"]),
                               ("共享", usage.get("shared_model"), usage.get("shared_limit"))):
        if limit is not None and used >= limit:
            return f"{label}模型额度已用尽（{used}/{limit} Token）"
    return ""


def action(kind, stage, detail):
    return {"kind": kind, "stage": stage, "detail": detail}


def setup_actions(setup):
    actions = []
    for stage, row in setup.items():
        if not row["selected"] or not row["reasons"]:
            continue
        kind = {"/accounts": "account", "/materials?tab=assets": "assets"}.get(row["action"], "plan")
        if "登录并确认小红书账号" in row["reasons"]:
            kind = "login"
        detail = f"{LABELS[stage]}：{'、'.join(row['reasons'])}"
        actions.append(action(kind, stage, detail))
    return actions


def writing_step(slots, setup, reasons, budget_reason, waiting_topic):
    if budget_reason:
        for _, stage, _, state, _ in slots:
            if state == "running":
                return None, f"正在{LABELS.get(stage, stage)}，完成后按预算检查下一阶段"
        return action("budget", "content", budget_reason), ""
    for _, stage, _, state, detail in slots:
        if state == "failed" and stage not in reasons:
            return action("continue", stage, f"{LABELS[stage]}失败，可由后台重试。{detail}"), ""
    if not waiting_topic:
        if setup["content"]["waiting_upstream"] and not any(
            stage in ("research", "peer_study", "organize") and state in ("ready", "running") and not reasons.get(stage)
            for _, stage, _, state, _ in slots
        ):
            return action("sources", "content", "写稿需要可用的整理资料，请检查来源"), ""
        return None, "等待后台推进今日任务"
    if setup["topics"]["selected"]:
        waiting = automatic_topic_work(slots, setup, reasons)
        if waiting:
            return None, waiting
    return action("topics", "topics", "当前没有可用选题，需要补充选题"), ""


def automatic_topic_work(slots, setup, reasons):
    for _, stage, _, state, _ in slots:
        if stage not in ("research", "peer_study", "organize", "analytics", "industry", "topics"):
            continue
        if state == "running":
            return f"正在{LABELS[stage]}，完成后继续选题"
        if state != "ready" or stage in reasons:
            continue
        if stage == "topics":
            return "等待后台检查本轮资料并生成选题"
        if setup[stage]["waiting_upstream"]:
            continue
        if stage == "research" and not setup["organize"]["selected"]:
            continue
        if stage == "analytics" and not setup["industry"]["selected"]:
            continue
        if stage in ("analytics", "industry") and setup["topics"]["waiting_upstream"]:
            continue
        return f"等待后台推进{LABELS[stage]}，准备可用选题"
    return ""


def guidance(daily, policy, slots, setup, budget_reason):
    if daily['archived']:
        return {'status': '当前业务或主题已归档', 'actions': []}
    if daily['business_paused']:
        return {'status': '业务已暂停', 'actions': [action('business', '', '当前业务已暂停，恢复业务后才能继续')]}
    if not daily["enabled"]:
        kind = 'topic_status' if daily['version'] else 'plan'
        return {"status": "当前计划未启用或已暂停", "actions": [action(kind, '', '当前计划未启用或已暂停')]}
    if policy["deadline"] and (daily["day"] > policy["deadline"][:10] or
                               (not daily['open'] and not daily['next_window_at'])):
        return {"status": "当前计划已到期", "actions": [action('deadline', '', '截止日期内已无可用运营时段')]}
    if not daily["open"]:
        return {"status": "等待下一运营时段", "actions": []}

    blocker = daily.get('blocker')
    if blocker and blocker['kind'] in {'verify_model', 'providers', 'files', 'folder'}:
        detail = blocker['detail']
        if daily.get('upstream_retry'):
            detail = '选题等待资料整理。' + detail
        return {'status':detail, 'actions':[{**blocker,'detail':detail}]}

    if daily.get('upstream_retry'):
        retry=daily['upstream_retry']
        return {'status':retry['detail'], 'actions':[retry, *setup_actions(setup)]}
    actions = setup_actions(setup)
    status = "等待后台推进今日任务"
    if policy["modules"]["content"] and daily["completed"] < daily["goal"]:
        primary, status = writing_step(slots, setup, daily["reasons"], budget_reason, daily["waiting_topic"])
        if primary:
            actions.insert(0, primary)
    elif daily["completed"] >= daily["goal"]:
        status = "今日新稿目标已完成"
    return {"status": status, "actions": actions}

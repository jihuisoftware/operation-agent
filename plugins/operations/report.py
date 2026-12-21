"""Immutable, timestamped daily snapshots built exclusively from durable records."""
import json
from datetime import datetime
from .feedback import review
from .policy import now_iso
from .publication_status import complete, display, platform_published


def append_daily_progress(store, day, lines):
    from .collection_ledger import load
    from .daily_tasks import manuscripts
    plan = load(store, 'daily-plan:'+day)
    if plan and not store.manual_run_id:
        completed = len(manuscripts(store,day)[0])
        lines.append(f"当日新稿 {completed}/{plan['goal']} 篇")
        if completed < plan['goal']:
            with store.connection() as db:
                reason = db.execute("SELECT detail FROM runs WHERE day=? AND stage IN ('content','topics','organize') AND state!='completed' ORDER BY rowid DESC LIMIT 1",(day,)).fetchone()
            lines.append(reason[0] if reason else '当日未产出足够的合格选题或稿件')
        return {'draft_goal':plan['goal'], 'completed_drafts':completed}
    return {}


def daily_report(store, day, delayed=False, *, revision_id=None):
    identity = f"report:{day}" + (f":manual:{store.manual_run_id}" if store.manual_run_id else "")
    if revision_id:
        identity += ':revision:' + revision_id
    attempt = getattr(store, 'resume_attempt', 0)
    if attempt:
        identity += f':resume:{attempt}'
    phase = getattr(store, 'report_phase', 'completed')
    if phase == 'paused':
        identity += ':paused'
    existing = [r for r in store.objects("report", day) if r["id"] == identity]
    if existing:
        return existing[0]
    from .workspace_execution import check_running
    check_running(store)
    run_scope = store.manual_run_id
    is_debug_scope = isinstance(run_scope, str) and run_scope.startswith("debug:")
    from .run_scope import ReportScope
    from .execution import phone_quality
    scope = ReportScope(store, day)
    from .report_execution import snapshot, observation_lines, preflight_lines
    execution = snapshot(scope)
    runs, actions, events = execution["runs"], scope.actions, scope.events
    version, policy = store.policy()
    versions = sorted({r["version"] for r in scope.runs} | {a["version"] for a in actions})
    history = {p["version"]: p["policy"] for p in store.objects("policy")}
    goals = [history[v]["goal"] for v in versions if v in history] or [policy["goal"]]
    from .report_sources import source_lines
    source_sections, source_count = source_lines(scope, actions)
    coverage = getattr(store, "run_options", None) or {}
    quick_coverage = bool(coverage.get("coverage") or coverage.get("quick"))
    external_mode = coverage.get('external_actions', 'readiness_only' if quick_coverage else 'enabled')
    preflight_only = external_mode == 'readiness_only'
    external_stages = {"publish", "comments", "dm", "follow"}
    execution_runs = [run for run in runs if not preflight_only or run["stage"] not in external_stages]
    preflight_runs = [run for run in runs if preflight_only and run["stage"] in external_stages]
    lines = [f"# {day} 运营日报", "", f"目标：{'；'.join(dict.fromkeys(goals))}", f"生成时间：{now_iso()}",
             f"规则版本：{versions or [version]}", f"延迟补生成：{'是' if delayed else '否'}", ""]
    if store.scope:
        lines.insert(2, f"业务：{store.scope['business_name']}；主题：{policy['topic']}；归属：{store.scope['business_id']} / {store.scope['id']}")
    lines.extend(preflight_lines(scope))
    lines.extend(["## 任务与执行", ""])
    if quick_coverage:
        action_text = {'execute_once': '外部动作直接在生产执行，每种最多 1 次，本次授权不改变日常计划',
                       'not_requested': '本次未请求外部动作'}.get(external_mode, '外部动作仅预检查，不执行')
        lines.extend(["## 快速模式限制", "", f"本次为快速模式：仅抽样 1 条来源；{action_text}。", ""])
    lines.extend(f"- {r['title']} · {r['state']} · {r['detail'] or '无补充说明'}" for r in execution_runs)
    if preflight_runs:
        lines.extend(["", "## 预检查结果", ""])
        lines.extend(f"- {r['title']} · {r['state']} · {r['detail'] or '无补充说明'}" for r in preflight_runs)
    if not execution_runs and not preflight_runs:
        lines.append("- 当日无执行记录；未据此推断任务已完成。")
    lines.extend(f"- 临时任务：{t['text']} · {t.get('state', 'pending')}" for t in scope.objects("task"))
    from .review_reporting import summary as review_summary
    lines.extend(review_summary(scope))
    lines.extend(source_sections)
    for brief in scope.objects("brief"):
        lines.append("\n结论与待核实信息（模型整理，来源 ID 可查）：\n" + json.dumps(brief["result"], ensure_ascii=False))
    lines.extend(["", "## 资料整理", ""])
    organization_batches = scope.objects('organization')
    for batch in organization_batches:
        lines.append('资料整理：' + batch['detail'])
        if batch.get('pending'):
            lines.append(f"- 仍有 {batch['pending']} 条资料待整理；下次执行资料整理会从未完成批次继续。")
    from .analysis_views import daily_lines
    lines.extend(daily_lines(scope))
    industry_reports = scope.objects('industry_report')
    for report in industry_reports:
        if report.get('pending'):
            lines.append(f"- 行业分析仍有 {report['pending']} 项证据待分析；下次执行行业分析会继续分批补齐。")
    lines.extend(["", "## 发布与互动", ""])
    for action in actions:
        if action["kind"] == "dm":
            lines.append(f"- 私信 · {action['state']} · {action['created']}")
            continue
        result = json.loads(action["result"])
        target = json.loads(action["data"])["target"]
        lines.append(f"- {action['kind']} · {action['state']} · {target} · {action['created']} · "
                     f"{result.get('manual_verification', {}).get('evidence') or result.get('evidence') or result.get('error') or '暂无结果证据'} · {result.get('url', '')}")
        if result.get('manual_verification'):
            human = result['manual_verification']
            lines.append(f"  人工结论：{human['state']}；{human['actor']}；{human['at']}；自动核对事实保留如下。")
        if action['kind'] == 'publish':
            status = display(action)
            lines.append(f"  执行：{status['execution']}；平台审核：{status['platform']}；内容核对：{status['content']}。")
    delivered = [a for a in actions if a['kind'] == 'publish' and platform_published(a)]
    lines.append(f"\n平台已发布 {len(delivered)} 篇，其中图文一致性待核对 {sum(not complete(a) for a in delivered)} 篇；不会重复发布。")
    completed = sum(complete(a) for a in actions)
    lines.append(f"\n已核对成功 {completed} 次；待审核或结果不明不计入成功。")
    for item in scope.objects("inbox"):
        if item.get("state") == "needs_review" or (item.get("state") == "archived" and item.get("legacy_state") == "needs_review"):
            lines.append(f"- 待处理 {item['kind']} · {item['id']} · {item.get('reason', '资料或授权依据不足')}")
    phones, phone_cursor = phone_quality.snapshot(scope, policy)
    lines.extend(phone_quality.lines(phones))
    lines.extend(_consumption(scope, source_count, len(actions)))
    from .report_summary import consumption, summarize
    lines.extend(["", "## Token 用量", "", *consumption(scope)])
    lines.extend(["", "## 异常与明日建议", ""])
    lines.extend(f"- 核对动作 {a['id']}：{a['state']}，未经核对不重复执行。" for a in actions if a["state"] in {"unknown", "blocked", "failed", "submitted"})
    lines.extend(f"- {json.loads(e['data']).get('error', '')}" for e in events if e["kind"].endswith("error"))
    feedback = review(store, day, scope=scope)
    lines.append(f"- {feedback['reason']}")
    lines.extend(f"- {s['platform']} · {s['account_id']} · 观察 {s['window_hours']} 小时 · "
                 f"有效 {s['sample_size']} 篇，缺失 {s['missing']} 篇。{s['text']} "
                 f"依据 {', '.join(s['metric_ids'])}。{s['caveat']}。" for s in feedback["suggestions"])
    lines.append("- 优先处理未完成任务，结合已收集来源继续验证选题；不自动扩大权限或额度。")
    daily_numbers = append_daily_progress(store, day, lines)
    lines.extend(observation_lines(execution))
    from .operator_experiments import report_lines
    decisions = report_lines(store,day) if not run_scope else []
    lines.extend(decisions)
    full_markdown = "\n".join(lines) + "\n"
    details_id = 'report-detail:' + identity
    store.put('report_detail', {'day': day, 'report_id': identity, 'markdown': full_markdown,
                               'created': now_iso(), 'resume_attempt': attempt, 'phase': phase,
                               'pause_observations': execution['pause_observations']}, details_id)
    markdown = summarize(scope, full_markdown, execution=execution)
    data = {"day": day, "markdown": markdown, "delayed": delayed, "created": now_iso(),
            "format_version": 2, "details_id": details_id, "resume_attempt": attempt, "phase": phase,
            "debug_id": run_scope if is_debug_scope else None,
            "coverage": {"quick": quick_coverage, "read_limit": coverage.get("read_limit"),
                         "query_limit": coverage.get("query_limit"),
                         "external_actions": external_mode}}
    data.update(_reading_summary(execution_runs, actions, daily_numbers, len(delivered)))
    phone_quality.attach(data, phones, phone_cursor)
    data['effect_review'] = feedback
    data['operating_review'] = decisions
    data.update(daily_numbers)
    identity = store.put('report_recalculation' if revision_id else 'report', data, identity)
    return {"id": identity, **data}


def _reading_summary(execution_runs, actions, daily_numbers, published):
    blockers = [r for r in execution_runs if r['state'] in {'failed', 'paused', 'interrupted', 'needs_attention'}
                and not r.get('historical_pause')]
    pending_actions = [a for a in actions if a['state'] in {'unknown', 'blocked', 'failed', 'submitted'}]
    results = [f"完成 {daily_numbers['completed_drafts']} 篇新稿"] if daily_numbers else []
    if not results:
        results.append(f"完成 {sum(r['state'] == 'completed' for r in execution_runs)} 个执行步骤")
    results.append(f"平台已发布 {published} 篇")
    if pending_actions:
        results.append(f"{len(pending_actions)} 项动作需跟进")
    if blockers:
        results.append(f"{len(blockers)} 个步骤需处理")
    return {
        'headline': '，'.join(results),
        'blockers': [{'title': r['title'], 'detail': r['detail']} for r in blockers],
        'follow_up': [{'id': a['id'], 'kind': a['kind'], 'state': a['state']} for a in pending_actions],
    }


def _consumption(scope, source_count, action_count):
    from .run_scope import call_count
    from .trial_attribution import excluded_ids
    runs, events = scope.runs, scope.events
    seconds = sum(max(0, (datetime.fromisoformat(r["ended"]) - datetime.fromisoformat(r["started"])).total_seconds())
                  for r in runs if r["ended"])
    calls = call_count(events)
    lines = ["", "## 数据与消耗", "", f"来源 {source_count} 条；外部动作记录 {action_count} 条。",
             f"模型调用 {calls} 次。未提供回执的费用未知，不记为零。", f"已结束任务耗时合计 {seconds:.1f} 秒。"]
    for event in events:
        if event["kind"] == "usage":
            usage = json.loads(event["data"])
            lines.append(f"- 模型用量回执：{usage.get('tokens') or '缺失'}")
            if usage.get("cost") is not None:
                lines.append(f"- 已知单次费用：{usage['cost']}（{usage.get('currency') or '回执未提供币种'}）；其他缺失费用不作推测。")
    metrics = scope.objects("metric")
    if metrics:
        with scope.store.connection() as db:
            excluded = excluded_ids(db)
        pending = sum(row["id"] in excluded for row in metrics)
        if pending:
            lines.append(f"- 有 {pending} 条试运营指标因网页信息与登记不符暂不参与分析，请核对原作品。")
            metrics = [row for row in metrics if row["id"] not in excluded]
    if not scope.batch:
        from .execution.publication_metrics import readings
        metrics.extend(readings(scope.store, scope.day, scope.day))
    for metric in metrics:
        value = metric.get("value")
        hours = metric.get("window_hours")
        window = f"观察 {hours} 小时" if hours else "观察时长未记录"
        reading = f"{value}{metric.get('unit') or ''}" if value is not None else "缺失"
        client = {"app": "手机", "web": "网页"}.get(str(metric.get("surface")))
        lines.append(f"- {metric['name']} · {reading} · "
                     f"{metric.get('definition', '口径未提供')} · {window} · 来源 {metric.get('source', '人工录入')} · "
                     + (f"采样端 {client} · " if client else "") +
                     f"统计时间 {metric.get('observed_at') or metric.get('day', '未提供')}")
    if not metrics:
        lines.append("- 未取得平台指标，不生成增长或转化率结论。")
    return lines

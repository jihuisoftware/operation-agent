# 运营决策 Agent

2026-12-23，分支 `operation`，基准 `131bcc567a`。开始时工作树干净。本轮修改尚未提交。

## 范围

- 每日经营研读和日内改排共用 `operator_research.decision_pass`。两者通过 [决策会话](../../plugins/operations/planning/agent.py) 调用当前配置的文本 Agent。会话工具限于本轮公开资料检索、原文片段、同口径指标比较和同类待办近七天的人工处理统计。
- 在 [证据核对](../../plugins/operations/planning/evidence.py) 中关联原文版本。保存时按原有事务复核资料、指标、执行范围和待办版本。保留风险审批、最多调整三项未开始任务、学习问题和周复盘规则。工具没有外部操作权限。
- 使用现有决策调用与 Token 预算。末次模型请求用于输出结论。保留连接故障、睡眠、超时和限流的区分，沿用原调度重试规则。信息采集评分及其额度设置未改动。

## 验证

- `HERMES_PYTHON="$PWD/.venv/bin/python" HERMES_TEST_FILE_RETRIES=0 scripts/run_tests.sh tests/plugins/test_operations_{decision_agent,metric_corrections,operator_console,plan_limits,plan_undo,platform_summary,agent_tools,session_authority,metric_windows,operator_acceptance,model_budget,industry_agent,learning_agent,collection_agent,trial_attribution,planning_recovery,trial_rollback,metric_samples,content_session,plan_reruns,sleep,recycle_materials,model_failures,model_recovery,model_diagnostics,token_usage,workflow,manual,quick_start}.py`，29 个文件共 257 项通过。
- 在临时业务库运行真实 Agent 流程，模型传输由本地测试替代。未重启用户的 Gateway，未验证线上模型的工具选择，未执行外部互动或发布。

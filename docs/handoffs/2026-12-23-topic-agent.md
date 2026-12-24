# 选题策划 Agent

2026-12-23，分支 `operation`，基准 `58f7980770`。开始时工作树干净。本轮代码、测试与说明尚未提交。

## 范围

- 手动生成、日常运营和内容生产补题都经过 [选题入口](../../plugins/operations/topics.py)，复用检查通过后直接返回，否则调用 [选题 Agent](../../plugins/operations/topic_agent.py)。与运营决策共用 [有限轮次会话](../../plugins/operations/planning/session.py)，各自使用独立权限和上下文。
- 初始输入使用整理摘要、受众、近期已发布标题和可公开的分析等资料。三个只读工具按需搜索本轮资料、读取原文和查阅已发布作品片段。缓存仍依据完整的近期作品输入计算。保留手动题目、旧候选兼容和原有调用及 Token 预算。
- 新候选只接受明确引用本批来源的题目，过滤同批及近期已发布的同名标题。保存时在同一写事务核对资料和整理记录，再更新摘要。模型不可用时逐条核验旧候选，排除已撤回的依据。
- 跨业务流水线测试补齐模拟桌面的笔记详情响应，核对每个主题的选题来源归属。没有修改线上评论逻辑。

## 选题评分

同日追加五项推荐分和桌面展示。权重与打分要求见 [评分规则](../../plugins/operations/topic_scoring.py)。只对新生成且引用合格的候选排序，保留低分项，未完整评分的排在末尾。旧批次与手动选择沿用原顺序。点击推荐分查看分项，未新增模型请求。

## 验证

- 临时业务库配合本地模拟的模型传输和桌面响应。未调用线上模型或真实平台，未重启 Gateway。
- `HERMES_PYTHON="$PWD/.venv/bin/python" HERMES_TEST_FILE_RETRIES=0 scripts/run_tests.sh tests/plugins/test_operations_{topic_agent,topics,analysis,source_library,topics_http,content_review,collection_rotation,partial_topics,incremental_cache,organization,frozen_inputs,prompt_inputs,decision_agent,planning_recovery,agent_tools,session_authority,workflow,flexible_day,content_session,manual,model_budget,quick_start,run_boundaries,report_summary,overview,execution_pause,content_writer,content_autorepair}.py tests/plugins/test_operations_{workspace_pipeline,debug,debug_authorization,industry_agent,learning_agent,recycle_materials,model_failures,model_recovery,token_usage,collection_agent,topic_summary}.py`，共 39 个测试文件，279 项通过。覆盖选题工具、撤回与恢复、缓存、工作流、跨业务隔离、调试、运营决策和共用工具。
- `.venv/bin/python scripts/check --base HEAD` 的 12 项检查通过，`git diff --check` 通过。
- 在 `apps/desktop` 运行 `../../node_modules/.bin/vitest run src/plugins/operations/topics-panel.test.tsx`，4 项通过。两个选题面板文件的 ESLint 检查和 `../../node_modules/.bin/tsc -p . --noEmit` 通过。未使用真实桌面窗口做视觉验证。

## 2026-12-24 选题响应解析

基准 `ba68452fbb`，分支 `operation`，开始时工作树干净。本次修复尚未提交。

- 只读检查本地诊断。模型在一次工具跟进后返回独立的 DSML 原文读取请求，结束标记为 stop。旧版本直接解码成 JSON，在第 1 行第 1 列失败。已用同结构离线响应复现。
- [文本工具请求识别](../../plugins/operations/planning/tool_response.py) 在选题与运营决策的 Chat Completions 会话内识别单条完整请求。核对本轮可用工具、参数和轮次后沿用原生调度及权限检查。未修改通用 JSON 解码器或增加调用上限。最终输出解析失败时，选题沿用当天同规则旧候选逐条复核流程。
- 使用本地失败响应只读回放并确认识别结果。复跑上面的后端测试并加入 `tests/plugins/test_operations_model_diagnostics.py`，40 个文件共 293 项通过。12 项代码检查及 `git diff --check` 通过。未启动或重启服务、调用线上模型或改写失败记录。

## 2026-12-24 按每日新稿缺口补题

基准 `f46e7552a8`。原来每天按资料组合先排选题，调整目标后继续任务还会重试其他失败步骤。现在 `daily_tasks.writing_demand` 先查已完成的原稿和可用题目，有题就先写。没有可写题目时才按缺口补至多 12 个，模型输入和保存结果都限制数量，并按当日已用标题去重。调试批次隔离覆盖候选、缓存和失败恢复，保留原稿历史与手动选题。只有每日新稿目标变更时，首次继续仅重试当时失败的写稿、选题任务，再次继续可重试其他任务。

选题会话每轮至多执行一次旧稿查询。文本工具请求支持一批多条，整批核验名称、参数及可用调用次数。模型仍输出合法工具请求时，预算允许才追加一次同会话、禁用工具的最终输出，保留原证据和费用记录。

原逻辑下复现优先选题、未按缺口补题、无关失败重试和多条工具请求处理失败。修改后通过 `scripts/run_tests.sh` 测试 59 个文件 483 项，补充边界用例后又通过 7 个文件 59 项（含重叠）。运行中的定时任务自动加载改动，15:30 使用 14 条资料补 1 题，15:35 第 9 篇完成，达标后无新增选题和写稿任务。文稿通过正文检查，初次图片审核未通过。未手动触发生产、重启或发布。

15:37 后台自动重做第 9 篇的封面，复检通过并进入排期。再次核对为 9/9，无补题或写稿任务。仓库 12 项检查和差异空白检查均通过。

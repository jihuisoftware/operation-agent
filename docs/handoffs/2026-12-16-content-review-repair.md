# 稿件审核修复

2026-12-16，基准 `f16da556b6`，开始时工作树干净。已实现，未提交。

- 在原有技术异常复检之后处理当天自动写稿的审核问题。按原稿每天仅允许一个独立修复任务，每个空闲轮次处理一篇。复用现有预算、版本记录、审核和排期，未降低门槛。
- [代码导航](../code-map.md#可选内容审核)。`repair_queue.py` 校验生产记录、授权与变更历史。仅采集上限或每日新稿目标变化时允许按当前策略重检。人工、旧日、已有发布记录、组图和待核对的付费任务不自动改写。
- `content_repair.py` 按原因修订正文、重做封面或复检。保留原版本，未通过时返回需人工核对。`runs` 的唯一约束保护执行与取消。桌面端展示“稿件审核修复”，不添加单独的生产模块开关。
- 修改前新增的回归用例中 6 项失败，修复后 `scripts/run_tests.sh tests/plugins/test_operations_{flexible_day,automatic_review,review_policy_http,content_autorepair,content_review,content_revision,content_writer,content_versions,workflow,plan_reruns,runtime_resume,kanban_publication,model_budget,content_repair,designer,designer_revisions,cover_assessment,upcoming,review_fixes,model_recovery}.py --tb=short` 通过 213 项。桌面 Vitest 的 upcoming、today-tasks、attention-page、plan-editor、token-usage/visuals 通过 25 项。改动文件 Ruff 和 `git diff --check` 通过。
- 使用临时数据副本核对入队条件和记录投影。已运行的定时调度自动加载新代码，观察到真实复检和重新设计任务。未手动调用生产、发布或重启服务。后续核对可按 `runs.stage='content_repair'` 查询。

## 每篇原稿每天最多修复两次

2026-12-17，基准 `62ab2a1844`，开始时已有 README 和首页交接记录改动。首次修复沿用原有的执行记录标识，结果为 `needs_attention` 或 `failed` 且仍符合条件时，下一空闲轮次可按最新审核意见再修一次。两次共用原稿和运营日计数，取消、跳过、执行中和已完成的任务均停止追加。正文修订、重做封面和图文复检共用两次机会，写稿过程的两轮修订单独计算。封面请求按修复任务去重，队列和执行记录显示轮次。

基准上新增的三项正文及取消用例失败，另复现第二次封面修复取回第一次失败结果。修复后按上文同组 20 个文件执行 `scripts/run_tests.sh`，216 项通过。改动文件 Ruff 和 `git diff --check` 通过。使用隔离测试数据和模拟模型，未触发实际发布或重启后台。

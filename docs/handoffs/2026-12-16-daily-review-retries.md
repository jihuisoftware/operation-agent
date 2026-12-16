# 每日写稿与审核异常恢复

2026-12-16，基准 `2af52e918b`，开始时工作树干净。本次修改已完成，未提交。

- 目标是避免某一篇自动审核异常后反复选择同一选题，保留现有发布门槛。
- [代码导航](../code-map.md#可选内容审核)。`daily_tasks.manuscripts` 兼容已有审核结论的历史稿件，`automatic_review.save_decision` 同事务记录每日成稿。无审核结论的中断仍能续检，缺素材的稿件不计入目标。
- `runtime._tick` 在正常任务空闲时交给 `review_retries`。当天每日写稿的正文检查发生模型输出、服务或连接错误后，每篇最多自动复检一次，每轮最多一篇。复用主题租约、预算和自动审核排期，人工接管、版本变化或已有发布记录均阻止复检。新检查失败不能沿用旧通过结论。
- 基准复现了首篇失败后不再换题和缺少复检，补充测试还复现了旧通过结论被复用。修复后通过 `scripts/run_tests.sh tests/plugins/test_operations_{flexible_day,automatic_review,review_policy_http,content_autorepair,content_review,content_revision,content_writer,content_versions,workflow,plan_reruns,runtime_resume,kanban_publication,model_budget}.py --tb=short`，共 140 项。改动文件 Ruff 和 `git diff --check` 通过。
- 用只读来源建立临时副本回放 12 月 15 日的选题，确认识别两篇成稿、下一题可执行、历史稿件未进入自动复检。未修改真实数据库，未重启后端或触发实际发布。运行中的后端需加载新版本后生效。

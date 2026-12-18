# 单篇稿件共用写稿会话

2026-12-18，基准 `f90dd6a3ab`，改动尚未提交。目标是让 Content 在一次连续写稿过程中保留上下文。此前的写稿流程见[历史归档](../dev-handoff.md)。

## 实现范围

- [内容生产入口](../../plugins/operations/content.py) 用 `closing(TextSession())` 管理单篇会话。首次写稿时才创建 Agent，正常结束或异常退出都关闭。已完成的稿件直接复用，无需创建写稿 Agent。
- [写稿流程](../../plugins/operations/content_writer.py) 固定系统提示，分轮传入任务和输出要求。提纲、正文、超长压缩和两轮自动修订沿用上一轮消息，每次请求独立预留和结算额度。新一轮明确提供可用来源和素材授权。
- 稿件质检独立执行。同题另写、后续单独调度的审核修复及中断重试均隔离。重试仍按原有签名检查提纲或草稿，不持久化 Agent 会话。详见[草稿与质检恢复](../../plugins/operations/README.md#草稿与质检恢复)。

## 验证

- 基准上的测试重现了五轮创建五个 Agent、超时前两轮创建两个 Agent。改动后两条路径均只创建一个 Agent。
- `scripts/run_tests.sh tests/plugins/test_operations_content_session.py` 通过 3 项。包含模拟模型接入真实 Agent 循环，验证请求前缀、稿件隔离、用量和超时恢复。
- 扩大回归范围后，`scripts/run_tests.sh` 覆盖内容生产、质检修复、预算、学习、评论、选题和快速启动等 28 个文件，246 项全部通过。`python scripts/check --base HEAD` 通过 12 项，`git diff --check` 通过。
- 未重启后端，未调用线上模型或发布真实图文。缓存命中率与实际费用未实测。

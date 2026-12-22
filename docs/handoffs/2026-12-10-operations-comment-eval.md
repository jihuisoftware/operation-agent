# 主动评论评测样本与运行方式

2026-12-21，基准 `0aef8802d3`，分离 HEAD。保留工作区已有的[评论提示词改动](2026-12-10-proactive-comment-style.md)和交接记录。本轮未提交。

- [评测入口](../../evals/operations_comments/run.py) 默认按原题、新题顺序运行 20 条。用 `--suite original` 保持旧题对比，用 `--suite extra` 运行[新增 10 条](../../evals/operations_comments/extra_cases.json)。题组信息只写入汇总，未给模型提供预期回答。
- 新题覆盖游戏、幽默、情绪分享、明确求助和信息不足。人工复核要点和费用见[评测说明](../../evals/operations_comments/README.md)。运行前校验必填字段和题目编号，防止结果混淆。
- `scripts/run_tests.sh tests/evals/test_operations_comments.py tests/plugins/test_operations_comment_generation.py` 19 项通过，`scripts/check --base HEAD` 12 项通过。使用模拟响应，未调用付费模型或发送评论。新题的实际生成风格和跳过情况仍待人工复核。

评测继续使用独立临时运营库和用量库，沿用生产文案校验、合法跳过与错误分类。每条笔记独立调用写作 Agent，评分另走辅助模型，未修改评分或发送权限。

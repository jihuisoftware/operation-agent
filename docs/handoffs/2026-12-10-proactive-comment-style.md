# 主动评论减少例行提问

基准 `7e7a4ef19a`，2026-12-10。仅调整 [主动评论生成提示词](../../plugins/operations/workflow.py)，让模型针对具体细节回应，求建议时给建议，有关键缺口才提问，材料不足时可返回空列表。

运行 `scripts/run_tests.sh tests/plugins/test_operations_workflow.py tests/plugins/test_operations_interaction_intake.py`，17 项通过。4 个全天流程组合失败于模拟模型读取缺失的 `sources` 字段。模拟测试未测量真实模型疑问句比例。

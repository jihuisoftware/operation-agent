# 图文提纲与文本审核异常恢复

2026-12-25，基准 `751a58210e`，分支 `operation`。开始时工作树干净，本次修改未提交。

- 例行任务曾因提纲 points 校验失败结束。旧记录未保存该次返回字段，不能确定具体是数量、类型还是缺字段。另一次质检已保存的脱敏响应在 JSON 末尾解析失败，离线重放复现第 1 行第 1032 列的原错误。
- [写稿流程](../../plugins/operations/content_writer.py)筛选超长提纲，复核证据并沿用原会话纠正格式，纠正后恢复原迭代限制。明确缺资料时直接跳过。[格式校验](../../plugins/operations/writing_output.py)只处理输出格式异常，在主题本地保留脱敏限长的异常字段。[独立审核](../../plugins/operations/content.py)与[空闲复检](../../plugins/operations/review_retries.py)共用一次重试，保留原有审核与发布限制。
- 基准新增用例复现 6 个失败场景。用 `scripts/run_tests.sh` 执行图文、审核、会话、预算和诊断等 16 个测试文件，199 项通过。`git diff --check` 与 `scripts/check --base HEAD` 通过。
- 未调用真实模型或发布内容，未重启后台，未更改既有生产记录。旧版任务需按原有流程复检，历史上没有保存的输出无法补录。

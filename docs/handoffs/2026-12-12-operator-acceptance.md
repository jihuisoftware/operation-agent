# 自主运营升级本地验收

> 2026-12-13 更新　下文保留修复前的历史结果。原先 53 项失败已处理。最新后端和桌面运营回归共 1,169 项全部通过，详见[历史失败修复与复测](2026-12-13-operator-regressions.md)。

2026-12-12，`operation` 基准 `c47b870258`，工作树含[自主运营优化](2026-12-12-operator-optimization.md)和后续修复，未提交。验收限定在本机隔离数据和模拟网页。没有登录真实平台、发送消息、发布稿件或调用付费模型。

## 2026-12-13 完整回归与基准比对

沿用 `operation` 分支基准 `c47b870258` 及未提交工作树。当前覆盖范围是本地运营后端、运营桌面 UI、模拟平台与离线检索。没有访问真实平台、调用付费模型、发送消息或发布内容。

### 后端

- 使用项目标准脚本，两个工作进程，关闭自动重试。范围包括 `tests/plugins/test_operations*.py`、`tests/devtools/test_operations*.py`、`tests/evals/test_operations_comments.py` 和 `tests/hermes_cli/test_operations_profile.py`。
- 首次完整跑完 116 个文件，728 项通过，55 项失败。基准副本复跑其中 27 个已有文件，168 项通过，52 项失败。剩余一个文件是本轮新增的验收用例。
- 修正后再跑全部 116 个文件，736 项通过，49 项失败。运营插件 38 项、调试工具 10 项、配置空间 1 项。按参数化用例的完整名称比对，49 项在基准上也失败。相同的用例名称不能证明所有报错根因一致。
- 通知调试的普通及快速模式现在只生成待审核方案，即使已授权问答完全匹配，也不自动批准。针对已有批准事项和不访问网页的回归均通过。调试快速流程另有一项在复跑时通过。
- 首轮独有的三项失败已处理。补全跨主题模拟配置，验证业务停止后拒绝转交。转交后到目标主题的私信台账核对归属。通用收件、日报正文与详情排除私信，另用公开评论验证当前批次的待办可见、其他批次不可见。

<details>
<summary>后端仍失败的 24 个文件，合计 49 项</summary>

| 用例文件 | 失败数 |
|---|---:|
| [test_operations_debug_cancel.py](../../tests/devtools/test_operations_debug_cancel.py) | 4 |
| [test_operations_pipeline.py](../../tests/devtools/test_operations_pipeline.py) | 2 |
| [test_operations_pipeline_http.py](../../tests/devtools/test_operations_pipeline_http.py) | 2 |
| [test_operations_selection.py](../../tests/devtools/test_operations_selection.py) | 2 |
| [test_operations_profile.py](../../tests/hermes_cli/test_operations_profile.py) | 1 |
| [test_operations.py](../../tests/plugins/test_operations.py) | 1 |
| [test_operations_account.py](../../tests/plugins/test_operations_account.py) | 4 |
| [test_operations_automatic_review.py](../../tests/plugins/test_operations_automatic_review.py) | 1 |
| [test_operations_blueprints.py](../../tests/plugins/test_operations_blueprints.py) | 2 |
| [test_operations_catchup.py](../../tests/plugins/test_operations_catchup.py) | 1 |
| [test_operations_content_revision.py](../../tests/plugins/test_operations_content_revision.py) | 1 |
| [test_operations_debug.py](../../tests/plugins/test_operations_debug.py) | 2 |
| [test_operations_dispatch.py](../../tests/plugins/test_operations_dispatch.py) | 1 |
| [test_operations_follow_messages.py](../../tests/plugins/test_operations_follow_messages.py) | 1 |
| [test_operations_interaction_intake.py](../../tests/plugins/test_operations_interaction_intake.py) | 9 |
| [test_operations_login_recovery_view.py](../../tests/plugins/test_operations_login_recovery_view.py) | 1 |
| [test_operations_manual.py](../../tests/plugins/test_operations_manual.py) | 1 |
| [test_operations_quick_start.py](../../tests/plugins/test_operations_quick_start.py) | 1 |
| [test_operations_review_fixes.py](../../tests/plugins/test_operations_review_fixes.py) | 3 |
| [test_operations_runtime_resume.py](../../tests/plugins/test_operations_runtime_resume.py) | 2 |
| [test_operations_template_fallback.py](../../tests/plugins/test_operations_template_fallback.py) | 1 |
| [test_operations_workflow.py](../../tests/plugins/test_operations_workflow.py) | 4 |
| [test_operations_workspace_pipeline.py](../../tests/plugins/test_operations_workspace_pipeline.py) | 1 |
| [test_operations_writing.py](../../tests/plugins/test_operations_writing.py) | 1 |

</details>

### 桌面运营 UI

使用已安装的同一套 Node 依赖，Vitest 每次只启用一个工作进程。运营 UI 全部 72 个文件中，378 项通过，4 项失败。在基准副本复跑相关的 4 个文件，34 项通过，6 项失败。当前 4 个失败用例均在基准中出现。消息页面的单条审核和执行用例已在当前版本通过。

| 位置 | 失败数 | 需要核对的差异 |
|---|---:|---|
| [采集额度](../../apps/desktop/src/plugins/operations/collection-settings.test.tsx) | 1 | 组件允许从 5 次开始选择，专项保存接口要求至少 100 次，历史额度提示不一致。 |
| [调试面板](../../apps/desktop/src/plugins/operations/debug/panel.test.tsx) | 2 | 用例在调试首页寻找两个历史续跑按钮。现有续跑入口在任务详情，需确认应保留的入口和原批次选择。 |
| [调试记录](../../apps/desktop/src/plugins/operations/debug/records.test.tsx) | 1 | 有诊断摘要的批次未展示用例要求的独立提示。 |

### 本轮修复与复查

- 调试工具改为直接生成待审方案，不再走会读取网页和执行已批准动作的日常运营路径。测试包含手动确认过的标准问答和已有待执行记录。
- 历史私信在同一业务的主题间转交时保留私信台账，通用事件不复制私信原文。业务停止后拒绝新转交。用户指南已更新接收、确认与只读核对流程。
- 新增三个跨模块场景，覆盖人工请求优先排序及旧提醒隔离、人工发布记录的域名与试运营轮次、跨天修改偏好需人员确认。
- 代码健康检查初次发现 8 处复杂度超限，拆分相关展示组件和后端校验后，`scripts/check --only health --base HEAD` 覆盖 146 个文件，0 阻断、0 提示。Desktop 类型检查、运营插件和本轮修改相关 Python 文件的 Ruff 检查、差异空白检查均通过。没有据此推断整个仓库的全部检查通过。
- 离线检索 7 项全部通过，覆盖旧规则撤回、长期偏好、单任务试验、次日恢复、缺少资料和业务隔离。该套件不测真实模型生成质量。
- 在逻辑拆分后额外复测 14 个相关后端文件，133 项全部通过。该集合与全量回归重叠，不能合并计数。

### 结论与待办

本地和模拟验收完成。核心定向用例通过，完整运营回归仍有 53 项失败，暂不具备完整放行依据。优先排查通知收取与旧模拟协议、发布审核与排期、调试流程和账号隔离。需要逐条区分产品缺陷和旧测试预期，保留人工授权及禁止重复提交的约束。真实平台能力与实际运营效果仍由人工另行验收。

## 2026-12-12 定向复测记录

| 范围 | 结果 | 主要检查 |
|---|---:|---|
| 后端 7 个文件 | 47 通过，0 失败 | 业务切换、通知权限撤回、审批准入、账号变化、私信人工核对、计划排序及重启、两期复盘、试稿额度、经验索引、学习证据和提醒 |
| 桌面 7 个文件 | 46 通过，0 失败 | 平台页切换、网页步骤留痕、原会话只读核对、桌面轮询、工作台、消息审批和暂停任务 |
| 离线经验检索 | 7 通过，0 失败 | 规则更新、长期偏好、单次试验、次日恢复、资料不足、同日其他任务和业务隔离 |
| 静态检查 | 通过 | Desktop 的 npm run typecheck，运营插件及本次验收涉及的后端测试文件 Ruff，git diff --check |

新增后端验收用例在 [test_operations_operator_acceptance.py](../../tests/plugins/test_operations_operator_acceptance.py)。浏览器使用模拟 DOM，只有在原会话找到唯一、明确引用原消息且文字一致的发出记录时才确认。真实网页能否提供相应标识需另行核实。

## 本轮定位和修复

- 复盘查询原先有六个占位符、五个参数，接入调度会报错。共享查询改为命名参数，并覆盖到期查询、人工采纳和跨期复盘。
- 无工作区的主动评论调用不再尝试读取经验。旧版回关方案可保存人工批准，模块停用期间仍禁止执行。已明确关闭的平台或通知分类不能通过历史方案重新发出。
- 新增审批截止时刻断言，解决测试依赖本机时间的问题。模拟登录经过执行器心跳与登录观察入口，实际账号核对保持生效。
- 更新模拟平台授权、通知分类和桌面回执协议。平台候选请求绑定当前连接，网页步骤记录兼容缺少载荷的调用。单条审批和批量操作分别核对各自的入口。

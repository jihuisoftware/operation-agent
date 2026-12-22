# 营运智能体 v0.4.0 源码交接

2026-12-22 · 开发分支 `operation` · 交接标签 `handoff-v0.4.0` · 产品代码 `9f9cef1eaf`

自动开发已暂停。此标签用于两人从相同源码接手。公开 Mac 下载仍为 v0.3.0。手机相关功能保留现状，暂停变更。后续需求只考虑一部手机，不扩展多机协作。历史设计或测试里涉及多机的内容仅供回归参考。

## 从同一版本开始

已有仓库先确认工作区干净，再取回标签。两人各选一条建分支命令，在自己的副本中执行。

```bash
git fetch origin operation tag handoff-v0.4.0
git show -s --oneline 'handoff-v0.4.0^{commit}'
```

| 建议分工 | 建分支命令 | 先验证的行为 |
| --- | --- | --- |
| 网页学习 | `git switch -c dev/web-learning handoff-v0.4.0` | 从未内置网站识别搜索、手动纠错、换词试跑，改版时停用，回退后重新验证 |
| 经营决策与持续学习 | `git switch -c dev/operating-feedback handoff-v0.4.0` | 建议可追溯到样本和预算，证据变化后撤回，重复样本不重复学习，已确认任务保持不变 |

- 网页学习从[入口识别](../../apps/desktop/src/plugins/operations/search-form.ts)、[窗口交互](../../apps/desktop/src/plugins/operations/search-lesson.tsx)和[规则版本](../../plugins/operations/search_lesson_versions.py)开始。首页的 `?s=` 搜索要求原搜索框可见且结果区有明确标记。
- 经营反馈从[目标](../../plugins/operations/operating_goals.py)、[专项学习](../../plugins/operations/operator_learning.py)、[计划](../../plugins/operations/planning/)和[经验](../../plugins/operations/operator_memory.py)开始。联调时一起检查搜索版本变化会使旧建议失效。
- 共同遵循[项目规则](../../AGENTS.md)和各区域说明。保留单一运营插件、会话缓存前缀和业务隔离。新技能不自动获得执行权，提交结果不明时先只读核对。

## 环境与验证

按[本地开发](../desktop-development.md#本地开发)使用各自独立的数据目录与运行目录。在同一环境启动或重启后台前，先执行 `./.hermes/bin/hermes gateway stop` 并等它结束。首次安装前端依赖在仓库根目录运行 `npm ci`。Python 测试使用[贡献指南](../../CONTRIBUTING.md)中的测试环境。不要复制其他人的登录信息、密钥或个人数据目录。

在仓库根目录复验交接范围。开发分支上检查自己的变更时，将检查基线改为 `handoff-v0.4.0`。

```bash
scripts/run_tests.sh tests/plugins/test_operations*.py tests/evals/test_operations*.py
npm run test --workspace apps/desktop -- src/plugins/operations electron/android
npm run typecheck --workspace apps/desktop
npm run build --workspace apps/desktop
scripts/run-in-hermes-env python scripts/check --base 408e252584
```

本机 Apple Silicon 验证通过。后台运营与评估 210 个文件、1,895 项，桌面运营与 Android 单元测试 120 个文件、1,355 项。桌面类型检查、源码构建、修改文件 ESLint 及 12 项项目检查均通过。Vite 报告 `advancedChunks` 配置弃用警告。另在离线 Chrome 运行[搜索演练](../../evals/operations_platforms/search.mjs)，13 个合成站点通过，没有访问真实账号。

## 待验项和回退

- 上一份本地 Mac 预览包曾在添加平台时等待超过 15 秒。源码已消除旧目录请求阻塞已确认保存的一种情况，尚未在新安装包上核实原现象。详见[验收矩阵](../architecture/05-acceptance.md)。
- 真实网站登录与写入、实际经营效果和模型账单、其他电脑安装、Windows、正式签名公证以及交接版本连续七天运行仍待验证。早期快照的运行时长不能算到本标签。
- 需要对照旧行为时，单独检出交接前的 `408e252584`。交接分支上只回退首页搜索可用 `git revert 9f9cef1eaf`。旧代码不识别新保存的首页搜索规则，请使用独立的空数据目录复测，保留原业务和数据备份。Git 回退不会恢复用户数据库。

更多入口见[代码地图](../code-map.md)、[交付设计](../architecture/04-delivery.md)和[分批记录](2026-12-19-operations-v1.md)。

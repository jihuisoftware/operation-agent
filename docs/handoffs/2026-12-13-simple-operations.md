# 桌面端简易运营

2026-12-13，分支 `operation`，基准 `67f356e6f7`。在已有未提交的[业务主会话](2026-12-13-business-conversations.md)和[助手头像](2026-12-13-assistant-avatar-plan.md)上继续简化日常操作。工作保留在本地，未提交。

## 用户路径与边界

- [使用指南](../user-guide.md#第一次使用)和[代码地图](../code-map.md)。普通启动进入当前业务会话。初始工作区可看离线演示、介绍业务或试写。停止状态、历史记录和直接链接保持原有归属。启动不发消息。
- [业务创建](../../apps/desktop/src/plugins/operations/business-folder-controls.tsx)使用本地规则提取建议名称、读者和关键词，沿用工作目录和项目关联核对。新建成功才停止原业务。新业务默认使用本地封面模板，未启用每日运营和外部动作。保留旧接口和复制配置。
- [计划编辑器](../../apps/desktop/src/plugins/operations/plan-editor.tsx)默认简易模式，首次进入专业模式才加载高级表单。内容助手、半自动运营和自主运营先确认选择，再保存。已有策略不自动迁移。半自动的人工审核限制在稿件评审、排期、看板和已有固定回复执行处校验。切换模式不撤销已提交的外部动作。
- 工作计划整合进度、排期、运营经验和平台研究。会话卡片按原始主题定位草稿和待跟进互动。[作品列表](../../apps/desktop/src/plugins/operations/work-gallery.tsx)按原稿归并续写草稿，独立副本仍保留，发布结果通过动作编号打开。扩展入口在「更多」和「设置 → 高级设置」。

## 本次验证

- 通过项目 `scripts/run_tests.sh` 在隔离目录运行 `tests/plugins/test_operations*.py`、`tests/evals/test_operations_comments.py`、`tests/devtools/test_operations*.py`、`tests/hermes_cli/test_operations_profile.py`。122 个文件，855 项通过。包括半自动审核、旧授权答复、重复创建、原稿和副本的区分。
- `npm run test:ui --workspace apps/desktop -- --maxWorkers=2 --testTimeout=60000` 覆盖运营插件及关联的 SDK、侧栏、启动、通知和会话组件。86 个文件，457 项通过。拆分每日摘要并统一运营总览标题后，复测 12 个文件 85 项通过，未重复计数。
- `npm run typecheck --workspace apps/desktop`、`python scripts/check --base HEAD` 的 12 项检查和 `git diff --check` 通过。
- 临时 Vite 构建和离线 Chrome 检查欢迎页与演示、连续输入业务介绍、计划权限确认和专业模式切换、作品跳转、窄屏设置。使用本地模拟数据，见[新建业务](../assets/readme/simple-setup.png)和[计划](../assets/readme/simple-plan.png)。
- 未重启正在使用的后台，未登录真实平台、使用付费服务、发布或打包。原生安装包、真实账号和公开发行由人工验收。

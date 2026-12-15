# 侧栏主导航

2026-12-15，基准 `d9c68fce16`，开始时工作树干净，本次修改未提交。

- [运营插件导航](../../apps/desktop/src/plugins/operations/plugin.tsx) 将原「更多」中的入口排在运营资料之后。看板和任务调试沿用各自的注册条件。
- 追加需求保留了前次已暂存的主导航调整，底部「运营平台」「设置」「更多」恢复为一行。显式配置 `more: []` 时保留禁用按钮，注册可用菜单项后自动启用。
- [侧栏](../../apps/desktop/src/app/chat/sidebar/navigation-sections.tsx) 在可用高度不足时允许主导航滚动。设计说明和使用指南已同步。
- 桌面 Vitest 运行 chat-sidebar.integration、sidebar-nav、overview 和 navigation-task-activity，27 项通过。额外用临时测试验证插件注册后的主导航顺序和底部入口。渲染进程 TypeScript 检查及 git diff --check 通过。未在实际窗口做目测。
- 底部布局更新后复测 chat-sidebar.integration、sidebar-nav 和 navigation-task-activity，21 项通过，包含空菜单和有内容的菜单。渲染进程 TypeScript 检查通过。

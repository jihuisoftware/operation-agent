# 运营平台手动添加与运营画面页签

2026-12-15，基准 `8aa509cbe2`，已实现并通过定向测试，未提交。开始时账号页已有隐藏试运营候选的改动，保留了隐藏效果。素材库相关并行改动不在本任务范围内。

- 入口见 [账号页面](../../apps/desktop/src/plugins/operations/accounts.tsx)、同目录 `manual-platform-controls.tsx` 和 `manual-platforms.ts`。常见名称匹配本地网址，未知名称要求补充网址，直接输入域名可改显示名称。
- [工作区接口](../../plugins/operations/dashboard/workspace_api.py) 和 [手动平台目录](../../plugins/operations/manual_platforms.py) 使用当前配置空间的账号偏好保存，校验业务归属，按名称和主机去重。移除只关闭入口和页签。
- [运营画面](../../apps/desktop/src/plugins/operations/platform-pages.tsx) 按需挂载手动页签，按连接、配置空间、账号和网站来源隔离登录分区。手动页不注入发布入口，不接入自动登录检查、授权、接管或任务分发。
- 桌面 `vitest run` 定向覆盖 accounts、worker、platform-logins、use-platform-login、use-operations-guest、login-page，53 项通过。渲染端 `tsc -p . --noEmit`、改动文件 ESLint 错误检查及 `git diff --check` 通过。
- `scripts/run_tests.sh` 运行 tests/plugins 下 test_operations_manual_platforms、test_operations_workspace_http、test_operations_login_status，6 项通过。使用仓库 PM 测试解释器与临时配置。
- 未重启使用中的网关，未使用真实第三方账号登录。运行中的旧版后端需要加载新代码才能保存平台。

# 运营桌面端合并冲突处理

2026-12-19，在 `operation` 的 `815bb9b7d5` 上继续合并 `origin/operation` 的 `0e98343e7f`。接手时有 6 个冲突文件，其余改动已暂存。按用户要求在本地完成合并提交。

- [执行窗口](../../apps/desktop/src/plugins/operations/worker.tsx)保留唤醒重验期间的只读心跳，轮询前后和任务准入后检查连接归属，保留领取与执行诊断。
- [登录观察](../../apps/desktop/src/plugins/operations/use-login-observation.ts)保留按连接上报和失败退避，在当前连接上记录同步失败，标明后台巡检来源。平台页保留诊断，原始任务页支持导出并说明图文排期自动继续的条件。
- 保留双方执行窗口测试和[用户指南](../user-guide.md)中的图片核对、同文排期说明。

桌面 Vitest 覆盖运营模块、Electron 登录诊断与电源日志，85 个文件 488 项通过。桌面 `npm run typecheck`、5 个冲突源码文件的 ESLint 和 `git diff --cached --check` 通过。`scripts/run_tests.sh` 覆盖睡眠、暂停、接管、同文核对、通知、存储并发、写作、发布图片和独立发布，9 个文件 87 项通过。未实机合盖或操作真实账号。

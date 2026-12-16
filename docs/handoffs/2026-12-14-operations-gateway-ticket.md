# 运营心跳、账号检查与 Gateway 取票超时

2026-12-14，基准 `8aa509cbe2`。开始时工作树干净，修复和测试尚未提交。

## 现象与修复

- macOS 开发版在执行器轮询与平台登录上报重叠时出现数据库繁忙、取票失败和 HTTP 超时。隔离复现使用临时 Profile、约 2.3 万条模拟资料和一条看板发布关联。
- [轮询](../../plugins/operations/workspace_broker.py)先提交主题心跳，再用读事务检查报告和看板回执，避免写主题库时读共享目录。[就绪检查](../../plugins/operations/readiness.py)在读事务中检查账号冲突和主题资料，避免扫描时持有共享目录写锁。接管租约仍由心跳等写路径清理。
- [请求归属](../../plugins/operations/dashboard/workspace_api.py)把数据库初始化和主题解析交给线程池，仍在请求上下文设置和恢复 ACTIVE_SCOPE，保留原有权限和 503 处理。
- [本机取票](../../apps/desktop/electron/local-gateway.ts)分别显示超时、Socket 错误码和响应过大，保留过期端点重连识别。未调整取票时限或后台心跳有效期。

## 验证

- 原代码在交错提交时阻塞约 15 秒。修复后同场景两个请求均成功，额外 36 轮并发无锁错误。独占锁对照中数据库打开需要等待，事件循环定时器仍按时触发。
- `scripts/run_tests.sh` 覆盖 `tests/plugins/test_operations_` 下的 storage_concurrency、kanban_publication、web_control、workspace_accounts、workspace_http、login_status、http、sleep，共 56 项通过。
- Desktop 的 `vitest run --project electron electron/local-gateway electron/plugin-ws-url.test.ts electron/profile-session-routing.test.ts` 使用项目 Python 3.14 设置 HERMES_PYTHON 和 HERMES_TEST_PYTHON，140 项通过，跳过 1 项 Windows 专用测试。Electron 类型检查和改动文件 ESLint 通过。
- 未重启用户的 Gateway 或桌面进程，未修改现有运营数据。实际睡眠唤醒场景仍待新进程加载代码后观察。

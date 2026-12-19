# 手动收件平台选择

2026-12-17，基准 `fe935e7740`。保留此前的微博、平台图标、登录和其他并行修改。用户确认是「消息处理 → 接收平台通知」勾选在重启后丢失。

- 旧版 `ctx.storage` 依赖当前窗口来源的 localStorage，读写失败时没有提示。之前测试复用了同一个 Map，未验证重启。没有确认该次丢失的具体触发条件或完整的原始勾选列表。
- 新版通过 `PUT /workspaces/pull-platforms` 保存到当前 Profile 的 `workspaces.db` 的 `preferences` 表，随 `GET /workspaces` 读取。跨业务和主题共用。未设置为 null，全部取消为 []，不会修改运营计划授权。默认本地配置在尚无数据库记录时可读旧选择。旧后端缺少字段时界面提示需更新并重启后端。
- `pull-platforms.ts` 按连接和 Profile 排队保存，离开页面不取消写入。写入时显示提示，失败回滚到最后确认值。手动选择与消息列表筛选、接收执行相互独立。
- 新增接口和冷启动用例改前失败。改后 `scripts/run_tests.sh` 覆盖 pull_platforms、notification_intake、weibo_notifications、manual_platforms 共 16 项通过，包含真实私有接口写入、独立 Python 进程重新打开临时库、配置隔离、非法值拒绝。桌面端相关 53 项测试通过，覆盖清空前端状态、连续快速选择、空选择、保存失败。渲染端类型检查、改动空白检查通过，消息页及其测试仍有既有 ESLint 错误。
- 未重启在用的 Gateway 或用户的桌面端，未修改真实运营数据。加载新后端后，旧选择若已丢失需重新勾选一次，等保存提示消失。

# 小红书图文发布前身份复核

2026-12-23，基准 `1d00b3db23`，开始时工作树干净。工作期间另一次提交 `4f0be788dc` 收入主要改动，其后增加的复核与测试仍在工作树。未改写提交或切换分支。

## 范围

- [发布执行入口](../../apps/desktop/src/plugins/operations/browser.ts) 在普通、视觉发布申请许可之前调用[发布账号复核](../../apps/desktop/src/plugins/operations/publish-login.ts)。识别创作者中心页头的本人主页链接。只有编辑页明确缺少身份标志时才打开同一账号分区的临时首页，读取后移除，不切换编辑页。
- 仅同步与命令匹配的实时身份，复核策略及编辑页后再进入提交阶段。自动监测继续处理退出、验证、换号。后端登录、一次性许可与防重限制不变。

## 验证

- 修改实现前，新增的六个桌面模拟场景均失败，未领取许可就显示已开始提交。最终在 apps/desktop 运行 Vitest 的 browser、browser-simulation、login-page、publication、use-platform-login、worker、write-session 七个套件，限制两个并行进程，192 项通过。首次高并发运行有一项 worker 通知定位失败，单跑与最终合跑均通过。渲染端 tsc 和改动文件 ESLint 通过。
- [离线 Chrome 与真实后端回归](../../evals/operations_platforms/README.md#写入领取与断线验证) 使用 `--chrome-publish-drift`，模拟编辑页上报 unknown 后通过同会话首页确认。许可前后按钮异常分别发放零份和一份许可，两次均未点击。
- 另用隔离临时目录和 Electron 本地模拟页面核对同账号、换号，临时页均移除且原稿保留。未使用真实小红书账号发布，未更改历史回执或重发。历史结果未知时仍应先只读核对。

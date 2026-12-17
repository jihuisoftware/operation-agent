# 账号默认审核后延迟发布

2026-12-16，基准 `f61992ea11`。已完成定向验证，未提交。工作树另有微博、智能浏览器和计划编辑器等并行改动。

- [账号排期](../../apps/desktop/src/plugins/operations/account-calendar.tsx) 暂时注释固定发布时间选项，保留可调延迟、时区和每日上限。已有固定设置在用户保存后切换，已自定义的延迟按原值回显。
- [后台日历](../../plugins/operations/account_calendar.py) 未配置时按审核通过后 5 分钟排期，沿用额度和占用校验。兼容旧客户端传入的固定时段。已排稿件沿用原时间。
- 业务会话确认具体时刻时，在复核和写入时沿用预览时间作为延迟计算起点，过期或目标变化需重新确认。延迟模式下允许单稿另行指定改期时间。
- `scripts/run_tests.sh` 定向验证账号排期、人工审核、自动审核、会话确认和看板发布，81 项通过。桌面 Vitest 覆盖 today-tasks、accounts、review-policy、content-review，19 项通过。渲染端 TypeScript、改动文件 ESLint 错误检查及 `git diff --check` 通过。
- 未重启运行中的服务，未向真实平台发稿。

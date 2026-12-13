# 一个业务一段主会话

2026-12-13，基准 `operation` / `67f356e6f7`。开始时工作树干净。本轮为本地改动，未提交或推送。

## 交付

- [侧栏工作区](../../apps/desktop/src/plugins/operations/workspace-picker.tsx)把当前业务放在「我的业务」下。点业务名称直接进入主会话，新业务保存成功后打开对应工作目录里的对话草稿。「会话历史与项目」可以展开搜索，通用会话在「更多」。主题对话和跨业务管理放入高级入口。
- [业务会话入口](../../apps/desktop/src/plugins/operations/business-chat.tsx)复用已打开的同来源草稿。首次发消息后按配置空间、业务 ID 和压缩链续接，改名、增加主题、暂停后恢复均保留主会话。旧主题聊天保留独立历史，不做历史数据搬迁或自动合并。
- [业务助手](../../plugins/operations/business_assistant.py)提供只读历史、助手称呼、预设头像和风格。历史业务从只读弹窗访问，可搜索已加载的内容和读取更早消息，不切换业务或启动任务。历史对话和已经缓存的提示不重写。服务端执行权沿用当前业务、任务版本与运行轮次校验。
- [会话卡片](../../apps/desktop/src/plugins/operations/assistant-cards.tsx)显示业务身份、计划、待决定项及分主题日报。使用同一任务修订接口，稿件审批和私信权限不变。已打开的原生对话页不会被强制关闭。业务停止后不能再通过它执行运营任务。
- [使用指南](../user-guide.md#在对话中管理运营)说明日常操作及旧入口的位置。保留应用原来的启动页，不自动发送欢迎消息或产生付费调用。

## 验证

- 使用 `scripts/run_tests.sh` 在隔离目录运行主会话、助手、主题对话、切换、运营工作台、工作区和产品化回归，11 个文件、81 项通过。包括 HTTP 配置空间隔离、并发绑定保护、压缩续接、历史只读和切换后恢复。
- Desktop 通过 `npm run test:ui --workspace apps/desktop -- --maxWorkers=1 --testTimeout=60000` 定向验证侧栏、SDK、业务会话、工作区、主题对话、首页与计划组件，12 个文件、83 项通过。包含新业务保存后进入首条对话且不启用每日计划。
- `npm run typecheck --workspace apps/desktop`、`python scripts/check --base HEAD` 全部 12 项和 `git diff --check` 通过。
- 离线 Chrome 使用真实组件、临时配置和演示数据，验证历史展开、搜索和退出。未启动真实后台或连接运营账号，未做完整安装包验收。

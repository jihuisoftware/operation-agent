# 小红书回复表情差异去重

2026-12-15，基准 `c8fdd8bc26`，开始时工作树干净。本次修改未提交。

- [消息处理入口](../code-map.md) 沿用平台原始标识。无平台 ID 时，`reply_variants.py` 在收件事务里核对账号、发送者、笔记、互动类型、正文、引用和平台时间，归并唯一匹配的尾部表情差异。保留两种网页标识，执行时仍要求唯一匹配。
- `message_storage.initialize` 首次创建回复索引时归并旧待办。原记录进入保留消息的处理历史。已在开发库定向归并用户指定的一对待审核记录，核对 5 条变为 4 条，均待审核。未执行平台动作。
- `HERMES_PYTHON=$PWD/.venv/bin/python scripts/run_tests.sh` 运行收件、通知、审核和共享账号等 8 个测试文件，71 项通过。桌面端 Vitest 运行 notification-page、reviewed-notification、reviewed-notification-page 和 message-page，26 项通过。渲染进程 TypeScript 检查、改动文件 Ruff 和 git diff --check 通过。
- 持续同步去重依赖新版后端，网页定位依赖新版桌面代码。未重启正在使用的服务，未在真实平台发送回复。

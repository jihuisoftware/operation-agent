# 运营助手虚拟人物头像实施与验收

2026-12-13，分支 `operation`，基准 `67f356e6f7`。起点已有未提交的[业务主会话调整](2026-12-13-business-conversations.md)、[整改计划](../assistant-avatar-plan.md)及尺寸预览。本轮按用户确认继续实施，保留已有更改。本地工作树尚未提交。

## 使用与实现

- [用户操作](../user-guide.md#给业务助手换头像)与[素材及提示词](../assistant-avatar-assets.md)。通过内置 image_gen 一次生成 6 × 4 图集，JPEG 约 445 KiB。保留旧 Emoji，未选过的人物按业务 ID 稳定分配。新业务可选择本地推荐并与创建业务一并保存。
- [业务资料](../../apps/desktop/src/plugins/operations/assistant-profile.tsx)与[选图](../../apps/desktop/src/plugins/operations/portrait-picker.tsx)支持预览、头像库、裁切和单次付费确认。自定义图经[后端](../../plugins/operations/assistant_portraits.py)重新编码，512 像素原图和 64、128、256 像素按需缩略图独立于可发布素材。业务备份包含已选头像。保留资料版本与业务轮次校验。
- [通用会话身份](../../apps/desktop/src/lib/chat-identity.tsx)以每个会话窗格为边界。业务插件通过已有会话归属或新草稿来源提供身份。会话头和空白欢迎区二选一，同组回复仅出现一次头像。侧栏、只读历史、计划、日报和应用内信息提醒复用同一个头像组件。系统级通知仍由系统决定图标与尺寸，错误提示保留严重性图标。
- [图库截图](../assets/assistant-avatar/gallery.png)和[窄栏深色截图](../assets/assistant-avatar/dark.png)使用本地组件、模拟业务资料和离线浏览器。右栏是独立挂载的资料编辑器，用于同时对比多个尺寸，实际会话点击头像打开弹窗。原设计稿与示意图保留。

## 验证

- 使用 `scripts/run_tests.sh` 隔离验证业务头像、会话、业务目录、备份、计费、运营计划、HTTP 及视觉流程，11 个文件 107 项通过。覆盖错误格式、旧版更新兼容、恢复校验、跨配置空间、重复生成拦截和未选用不保存。
- 桌面运营与相关组件 `npm run test:ui --workspace apps/desktop -- --maxWorkers=1 --testTimeout=60000`，84 个文件 445 项通过。最终 JPEG、标题点击和冲突保护等调整后定向复测 10 个文件 82 项通过，范围重合，未累加计数。修正旧测试使用的英文按钮名称，保留复制、分支与通知堆叠断言。
- `npm run typecheck --workspace apps/desktop`、`python scripts/check --base HEAD` 的 12 项检查和 `git diff --check` 通过。临时 Vite 构建与 Chrome 实测会话顶部 36 / 32、回复 28 / 24、资料 96 / 80 像素及本地裁切、弹窗关闭。
- 未使用实际业务数据、未发起用户配置的付费生图、未重启后台或打包发布。生成接口使用模拟提供方。完整 macOS / Windows 安装包、原生通知与所有系统缩放组合仍待原生验收。

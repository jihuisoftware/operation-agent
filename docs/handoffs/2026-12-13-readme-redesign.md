# 非编程用户 README 改版

2026-12-13，基准 `28d1f4a5cb`。工作树已有本任务的[方案稿](../readme-redesign-plan.md)和本记录。用户确认突出设计、使用真实图片后已完成本地改版，未提交。未更改产品代码、实际配置或发布渠道。

[README](../../README.md)以社区咖啡店选豆问答为例，先看三种封面、三张内页和编辑器，再了解今日计划与试写。细则补入[使用指南](../user-guide.md)，跨平台构建入口移入[开发文档](../desktop-development.md#跨平台测试包)。预览期没有添加虚构的下载地址。

十张本地图片存放在 `docs/assets/readme/`。横幅使用应用图标、实拍照片与本地生成的手写封面。两张 Unsplash 摄影作品的作者、来源与使用许可见首页末尾。文案由人工编写，样张通过封面插件和 `visual_render.render` 排版。截图由 Vite 离线构建真实的 DocumentEditor、TaskList 和 OperationFields，使用演示数据，在临时 Chrome 配置下截取。未调用收费模型、启动服务或访问真实运营账号。

本地用 marked 解析 README，Chrome 检查 1000、375、320 像素宽度，十张图均正常加载，无水平溢出。逐项检查 37 处本地图片、文件和锚点引用。`git diff --check` 通过。未运行产品回归、线上 GitHub 预览或读者试用。下一步可在实际仓库预览后邀请非编程用户试读。

# 桌面安装包公开下载

2026-12-19，基准 `a71d99d2fb`，起始分支 `operation` 工作树干净。用户确认公开未公证的 Mac 预览版，Windows 仍在验证。首页只链接已验证的公开附件。此次没有开启自动更新或正式版发布。

- [构建与发行](../../.github/workflows/desktop-installers.yml)保留手动构建和可选草稿入口。经确认的 Mac 预览版用专用标签触发。版本、签名验收和下载入口更新见[开发指南](../desktop-development.md#创建安装包草稿与更新下载入口)。
- 首次构建在检出时因遗留的 tinker-atropos 引用失败。移除 gitlink 并忽略旧本机目录，保留本地工作树。r2 在 GitHub 发布，但同提交本机应用的 Electron 资源签名校验失败。请使用 r3，未删除历史发行记录。
- [r3](https://github.com/jihuisoftware/operation-agent/releases/tag/mac-preview-v0.1.0-r3) 对应 `edacbbf740`，仅 Apple Silicon，macOS 13+。提交构建在没有分发身份并明确关闭身份自动发现时，对 Electron 框架、辅助应用和外层应用依次做临时签名。该签名不证明发布者身份，仍可能被系统拦截。
- [GitHub 构建和发布](https://github.com/jihuisoftware/operation-agent/actions/runs/50441040427)通过 DMG、Info.plist 和深度严格签名检查。匿名下载返回 HTTP 206，验证前 4096 字节和总长度 1589178019。清单摘要及清单中的 DMG 摘要与 GitHub 记录相符，未在本机完整下载线上 DMG 或进行全新用户安装验收。
- 本机隔离构建 r2，复现并对实际应用副本验证临时签名修复。打包、版本与下载相关 Python 测试 25 项通过，签名相关桌面测试 18 项通过、3 项仅 Linux 或 Windows 运行。桌面类型检查和项目 12 项检查通过。离线 Chrome 检查了预发布首页的 320、375、1000 像素宽度，包含深色模式。发布后用匿名 API 同步了首页。

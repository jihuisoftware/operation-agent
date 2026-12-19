适用于 **Apple Silicon（M 系列芯片）· macOS 13 或更高版本**。

**此预览版未使用 Developer ID 分发签名，未经过 Apple 公证，macOS 可能阻止打开。** 仅供自愿试用，正式环境请等待完成签名和公证的版本。若系统提示应用损坏或无法验证，先停止安装并核对来源，不要关闭系统安全防护。

**轻量版包含本机后台、内嵌运营浏览器、Python、Node.js 和 FFmpeg。** 无需自行安装开发工具。独立 Chromium、本地推理等可选工具不再预装，首次使用部分功能或重建运行环境时可能需要联网。安装后，应用名称显示为 Hermes Agent 和一段版本标识。

1. 在本页 Assets 下载 `Operations-Agent-macOS-arm64.dmg` 和 `SHA256SUMS.txt`，放在同一文件夹。不要选择 Source code 源码包。
2. 在该文件夹打开终端，运行 `shasum -a 256 -c SHA256SUMS.txt`。确认安装包显示 OK，再打开 DMG，将应用拖到「应用程序」。
3. 首次打开后，在「设置 → AI 服务」连接文字模型，选择「先试写一篇」。试写无需登录小红书，不会发帖。外部模型可能收费。

升级前请备份业务。预览版按构建提交隔离应用数据，可能显示为独立应用，不提供自动升级保证。

[安装说明](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/desktop-install.md) · [使用指南](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/user-guide.md)

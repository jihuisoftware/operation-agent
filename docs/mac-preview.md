适用于 **Apple Silicon（M 系列芯片）· macOS 13 或更高版本**。

**此预览版未使用 Developer ID 分发签名，未经过 Apple 公证，macOS 可能阻止打开。** 仅供自愿试用，正式环境请等待完成签名和公证的版本。若系统提示应用损坏或无法验证，先停止安装并核对来源，不要关闭系统安全防护。

**轻量版包含本机后台、内嵌运营浏览器、Python、Node.js 和 FFmpeg。** 无需自行安装开发工具。独立 Chromium、本地推理等可选工具不再预装，首次使用部分功能或重建运行环境时可能需要联网。安装后的应用名称为「营运智能体」。

## 0.3.0 更新

- 欢迎页可以检查文字模型配置、填写主题与读者，直接生成一篇草稿。试写不启用每日运营，也不发布或联系读者。模型调用可能收费。
- 工作计划把需要核对的任务单独列出。完成任务后，可以为该主题记录读者反馈。
- 「关于与更新」支持检查新版、下载并校验 DMG，也可以复制问题描述，自行决定是否提交到公开反馈页。

## 安装与升级

1. 在本页 Assets 下载 `Operations-Agent-macOS-arm64.dmg` 和 `SHA256SUMS.txt`，放在同一文件夹。不要选择 Source code 源码包。
2. 在该文件夹打开终端，运行 `shasum -a 256 -c SHA256SUMS.txt`。确认显示 OK。
3. 升级前请备份业务，等运行中的任务结束并完全退出旧版。打开 DMG，把「营运智能体」拖入「应用程序」。
4. 从 0.1.1 升级时，旧应用名为 `Hermes Agent a58a9aa`。请启动「营运智能体」，核对模型、草稿和平台账号。旧版和新版不要同时运行。平台登录如已失效，需要重新登录。

已安装的 0.1.1 需要手动升级一次。从本版起，Mac 轻量版可自动检查新版本。下载后仍需自行确认安装。

[安装说明](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/desktop-install.md) · [使用指南](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/user-guide.md)

# 安装营运智能体

[返回下载区](../README.md#下载与试用) · [查看所有发行版本](https://github.com/jihuisoftware/operation-agent/releases) · [第一次试写](../README.md#第一次使用)

打开下载区，先确认页面上有适合自己电脑的 DMG 或 EXE。若只显示源码运行指南，说明该平台还没有可从首页下载的安装包。GitHub 自动提供的 `Source code` 压缩包只包含源码。

> **Mac 预览版**　标签以 `mac-preview-` 开头的安装包未使用 Developer ID 分发签名，也未通过 Apple 公证。macOS 可能阻止打开。若需要经过公证的版本，请等待正式发行。预览版可能按构建提交使用独立数据目录，升级前请备份。

请使用 [0.1.0-r3 的 DMG](https://github.com/jihuisoftware/operation-agent/releases/tag/mac-preview-v0.1.0-r3) 或更新版本。r2 存在应用签名不匹配的问题。r3 已重新签署应用和内嵌组件，并通过临时签名完整性校验。安装后应用名为 `Hermes Agent edacbbf`，末尾七位对应构建提交。

## 选择安装包

| 电脑 | 下载文件 | 如何安装 |
| --- | --- | --- |
| Apple Silicon，macOS 13 或更高版本 | `Operations-Agent-macOS-arm64.dmg` | 在苹果菜单的「关于本机」确认芯片。打开 DMG，把应用拖到「应用程序」，再从那里启动。 |
| Windows x64 | `Operations-Agent-Windows-x64-Setup.exe` | 在「设置 → 系统 → 系统信息」确认处理器架构。核对发布者后双击运行，按安装向导完成安装。 |
| Windows x64，需要离线依赖缓存 | `Operations-Agent-Windows-x64-Full-Setup.exe` | 选完整版即可，无需同时安装轻量版。使用在线模型和平台仍需联网。 |

预览版请先阅读对应版本的已知问题。升级前建议[备份业务](user-guide.md#存储管理与业务备份)。系统提示发布者无法验证或应用损坏时，请先停止安装，检查下载来源和发行说明。

## 校验下载文件

在同一版本的发行页下载 `SHA256SUMS.txt`，和安装包放在同一目录。在该目录打开终端，计算文件摘要，与清单中同名文件所在行逐位对照，大小写不限。如果不同，请重新下载。以下命令假定浏览器保留了原文件名。

**macOS**

```bash
shasum -a 256 Operations-Agent-macOS-arm64.dmg
```

**Windows PowerShell**（完整版请换成对应文件名）

```powershell
Get-FileHash -Algorithm SHA256 .\Operations-Agent-Windows-x64-Setup.exe
```

## 第一次打开

1. 到「设置 → AI 服务」选择文字模型，登录或填写服务密钥。[连接模型](user-guide.md#1-连接一个-ai-模型)
2. 点「先试写一篇」，填入主题和目标读者，生成第一篇草稿。试写会调用模型，可能产生费用。
3. 打开草稿检查事实和来源。试写无需登录运营平台，也不会启动每日运营。需要持续运行时，再[设置计划、权限和预算](user-guide.md#3-检查计划再决定是否开始)。

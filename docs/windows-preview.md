适用于 **Windows x64**。请在「设置 → 系统 → 系统信息」确认处理器架构。

**当前轻量预览版未签名，Windows 可能提示发布者未知。** 仅供自愿试用。遇到拦截时请停止安装并核对来源，不要关闭系统安全防护。需要已签名版本的用户请等待正式发行。

安装包包含本地后台、内嵌运营网页、Python、Node.js 和 FFmpeg，无需另装开发工具。首次使用独立浏览器、本地推理等可选功能，或重建运行环境时，可能需要联网下载依赖。使用在线模型可能产生费用。

## 安装与升级

1. 在本页 Assets 下载 `Operations-Agent-Windows-x64-Setup.exe` 和 `SHA256SUMS.txt`，放在同一文件夹。GitHub 的 Source code 压缩包只包含源码。
2. 在下载文件夹打开 PowerShell，运行下方命令。将结果与 `SHA256SUMS.txt` 中的摘要逐位比较，忽略大小写。如果不一致，请勿运行。
3. 如已安装旧版，请先在「设置 → 存储与备份」备份业务，等任务结束并完全退出旧版。双击 EXE，按向导完成安装。
4. 启动「营运智能体」，核对当前业务、草稿、模型与平台账号。建议先试写一篇草稿。需要时重新登录平台。

```powershell
Get-FileHash -Algorithm SHA256 .\Operations-Agent-Windows-x64-Setup.exe
```

本预览版需手动下载更新。跨版本升级、卸载重装和真实平台账号操作仍在验证中。

[安装说明](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/desktop-install.md) · [使用指南](https://github.com/jihuisoftware/operation-agent/blob/operation/docs/user-guide.md)

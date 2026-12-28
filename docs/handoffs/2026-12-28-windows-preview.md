# Windows x64 轻量预览版

2026-12-28 从 `operation` 的 `faa87f8167` 构建 [Windows v0.4.0](https://github.com/jihuisoftware/operation-agent/releases/tag/windows-preview-v0.4.0)。保留原有 [Mac v0.3.0](https://github.com/jihuisoftware/operation-agent/releases/tag/mac-preview-v0.3.0)。Windows 包未签名，标记为预发布，未开启正式更新通道。

- 本地和 [GitHub Actions](https://github.com/jihuisoftware/operation-agent/actions/runs/52249246251) 均通过 Windows 打包与隔离启动检查。本地大文件上传中断，已清理本次未完成的草稿。公开附件均取自同一次 Actions 构建，本地构建的文件摘要不同。
- 公开 EXE 为 586146800 字节，SHA-256 为 `9553c1abfd5a83d54a0f6ff75c8cd386bc25c22081ffa6ba007ee8d362672ab8`。GitHub 的两个附件摘要和清单内容相符。匿名获取清单返回 HTTP 200，读取 EXE 前 4096 字节返回 HTTP 206，核对了文件头和总长度。未完整回下载公开 EXE，未在真实用户环境安装或升级。
- [下载入口生成器](../../scripts/releases/desktop_downloads.py)验证两个平台各自的预览标签和摘要。用 [双平台命令](../desktop-development.md#发布-windows-轻量预览版并保留-mac-下载)更新 README。下载测试 6 项通过。

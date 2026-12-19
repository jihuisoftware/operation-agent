# Mac 轻量预览版 0.1.1

2026-12-19，基准 `19fcdde071`，开始时 `operation` 工作树干净。用户确认验证后公开未公证的轻量版，不保留公开完整版。承接[首版下载](2026-12-19-desktop-downloads.md)。

- `001f361b33` 共用 Mac 和 Windows 的轻量本地运行环境。6 个托管工具、22 组已满足依赖，包含 Python、Node.js、npm、ripgrep、FFmpeg 和 uv。省略离线缓存，可选能力和依赖重建可能需要联网。保留原有签名发行、商店、远程客户端及 Windows 的独立选择。
- [公开构建](https://github.com/jihuisoftware/operation-agent/actions/runs/50447840582)使用 `a58a9aa5db` 和标签 `mac-preview-v0.1.1`。签名为临时签名，未公证。下载为 472416613 字节，较 r3 的 1589178019 字节减少 70.3%。`061c36b792` 将 [README](../../README.md) 切换至新版。
- [一次性核验和旧包下架](https://github.com/jihuisoftware/operation-agent/actions/runs/50449144154)匿名下载新版 DMG 和清单，核验两者的 SHA-256，并核对首页及旧版附件 ID。GitHub API 回读确认 r2 与 r3 的公开附件均已清空，保留原说明与 Git 标签。未修改正式版自动更新渠道。

## 验证

- `scripts/run_tests.sh` 覆盖 test_desktop_preparation、test_native_build、test_bundle_native、test_desktop_downloads、test_package_desktop，macOS 共 47 项通过。项目 `scripts/check --base 19fcdde071` 12 项通过，检查过工作流语法、文档引用和 Git 空白字符。
- 本机临时副本通过 `bash release.sh macos` 生成 474238808 字节 DMG，映像、Info.plist、应用和嵌套组件临时签名通过。本机及 GitHub 均运行[轻量版启动检查](../../scripts/bundles/mac_compact_smoke.py)，使用独立临时目录并关闭延迟安装，导入运营依赖，先停止隔离后台，再确认启动就绪并停止。
- 未验证 Windows 真机、全新用户从 Finder 安装、外部模型调用或真实平台发布。可选工具按需安装仍依赖网络和本机设置。

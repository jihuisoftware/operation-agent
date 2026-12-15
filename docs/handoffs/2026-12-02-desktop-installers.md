# 跨平台安装包入口

2026-12-15，基准 `ee6d772d72`，改动在工作树。`bash release.sh windows` 默认生成轻量版，`--full` 选择完整包，`all` 通过 Actions 传递相同选项。两版共用原生构建与临时盘符封装流程。轻量版通过 PM 选择工具、Python 依赖和可按需安装的能力，保留 FFmpeg，省去离线依赖缓存。用法见[Windows 测试包](../windows-development.md#选择-windows-安装包)。

实测重新构建轻量后台，复用同一提交的 Electron 前端。禁用按需安装后，独立配置下 Gateway 就绪且接受 WebSocket 连接，原生窗口检查通过，包内 PM 检查通过，6 种中文封面模板渲染成功。Inno Setup 生成 581,482,394 字节的 Compact-Setup.exe，相比原完整包缩小 69.5%。样包验证两种参数和输出命名。代码健康检查通过。桌面构建回归 23 项通过，5 项在原提交同样失败，涉及 Windows 上的 light 测试夹具、PM 锁文件和符号链接权限。待验证完整安装、升级、签名、轻量 MSIX、可选工具联网下载和远程工作流。

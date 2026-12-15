# 跨平台安装包入口

2026-12-15，基准 `4442ce56a1`。根目录 `release.sh` 发行目标为 Windows x64 和 macOS arm64。Windows 在解包应用启动检查通过后使用 Inno Setup 生成 EXE。封装期间用 subst 将 win-unpacked 映射到空闲盘符，优先选择 R:，退出时撤销本次映射。输出仍在 `apps/desktop/release/`。跨平台请求按提交分派到 GitHub Actions，并按运行编号下载产物。

在 Windows 上用实际构建中路径达到 260 字符的 8 个文件和带空格的主程序名制作临时样包。Git Bash 语法检查、Inno Setup 实际编译、故意编译失败后的盘符回收、R: 占用时切换 S: 并保留原映射均通过。样包测试替代了前置构建与启动步骤。本次未重跑完整安装包构建、安装、签名或 Actions。

# 跨平台安装包入口（2026-12-02）

基准 `d65050ac19`。根目录 `release.sh` 发行目标为 Windows x64 和 macOS arm64。Windows 在解包应用启动检查通过后使用 Inno Setup 生成 EXE。跨平台请求按提交分派到 GitHub Actions，并按运行编号下载产物。使用方法见根 README 的打包段落。

已检查 Bash 语法、工作流 YAML、参数和失败退出码。在临时仓库用替代命令验证了 Windows 主程序名称含空格时的编译参数，并模拟了远程分派、等待和下载。完整原生编译、实际 Actions 运行、安装和签名尚待验收。

# Windows 封面字体回退

基准 `9ceb1c204d`。Windows 优先使用系统和当前用户字体目录中的五个预设文件。全部缺失时，在这两个目录里查找其他字体，并用 Pillow 试绘「中文简图」排除缺字和损坏的候选。

macOS 上运行 `scripts/run_tests.sh tests/hermes_platform/test_windows_fonts.py`，3 项通过，1 项 Windows 原生测试待在 Windows 上验证。

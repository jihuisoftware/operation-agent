# Windows 封面字体回退

基准 `69eebc95a5`。Windows 平台标识为 `win32`，旧判断导致三个字体入口都跳过 Windows 字体目录。已修正判断，补充等线、Noto 简体、思源等常用候选。预设和扫描发现的字体均按实际文件校验中文字符。

Windows 实机上，修改前字体回归 2 项失败。修改后运行 `scripts/run_tests.sh tests/hermes_platform/test_windows_fonts.py plugins/cover-designer/tests/test_design.py tests/plugins/test_operations_designer.py`，18 项通过，包括 1080×1440 中文模板渲染。普通、手写、宋体分别命中 msyh.ttc、simkai.ttf、simsun.ttc。未重启现有 Gateway 或重新提交用户任务。

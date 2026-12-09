# 小红书空主页首发

2026-12-09，基准 `bb9654ceb2`。修复及回归测试在工作树中，尚未提交。

桌面发布前会读取当前账号的已有笔记。在个人主页出现「你还没有发布任何内容哦」时，[页面读取器](../../apps/desktop/src/plugins/operations/publication-page.ts) 现在能返回已就绪的空列表。

浏览器模拟在修复前复现了首发被阻止。修复后，空发布列表能完成一次模拟提交，仅显示空收藏提示的页面仍会等待并超时。运行 `npm test --workspace apps/desktop -- src/plugins/operations/browser-simulation.test.ts src/plugins/operations/publication.test.ts src/plugins/operations/browser.test.ts`，47 项通过。验证范围为本地模拟。

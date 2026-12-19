# 手动平台搜索教学的离线浏览器验证

在已安装工作区依赖和 Google Chrome 的电脑上，从仓库根目录使用 Node 22 运行以下命令。

```sh
node evals/operations_platforms/search.mjs
```

[脚本](search.mjs)用 esbuild 打包并压缩实际桌面读取器，在 Playwright 新建的无头 Chrome 实例中执行。访问的两个演示域名使用本地拦截返回 HTML。页面只接受本站首页与搜索页的 GET 请求，其余请求一律中止。不需要登录、模型凭据或正在运行的 Gateway。

每个页面先用真实表单搜索，再从结果页推导路径、参数和布局。分别验证文章卡片和列表，检查两个关键词、明确空结果、隐藏链接过滤、密码框出现后不再导航。两站分别在流程中途由卡片切换为列表、由列表切换为卡片。旧版应报告布局变化，重新识别后需用两个关键词验证新规则。每个站点只允许八次文档请求。失败时按断言退出。

此脚本覆盖网页读取与导航。桌面面板和主题切换由 `worker.test.tsx` 覆盖，后端在临时 Profile 上由 `tests/plugins/test_operations_search_lessons.py` 验证。三组测试不代表打包版 Electron 的完整联调或真实站点兼容性。

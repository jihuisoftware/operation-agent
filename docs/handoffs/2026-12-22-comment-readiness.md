# 主动评论候选与发送控件检查

2026-12-22，基于 `operation` 的 `786dae2b4e`。开始时工作树干净，后续按用户要求在同一批未提交修改上调整主动评论暂停范围。未通过真实账号发送或重发评论。

- [候选页就绪](../../apps/desktop/src/plugins/operations/page-ready.ts)在打开笔记前等待目标编号，其他卡片先出现不会结束等待。打开时仍从当前页面重新核对入口。首次读取列表仍支持明确的空结果。
- 快速实测曾取得 20 条搜索摘要，模型返回空动作。现由[主动评论工作流](../../plugins/operations/comment_outreach.py)逐篇打开笔记并核对账号与候选编号。快速实测最多读取 3 篇、尝试提交 1 条。常规任务最多读取 30 篇内的候选，详情读取数受动作上限与模型额度约束。
- [评论生成](../../plugins/operations/comment_generation.py)逐篇使用正文、最多 3 张缩略图和 10 条可见评论。图片只从允许的小红书域名下载，发送给视觉模型的是缩略图数据。没有图片时可用正文，只有搜索摘要或标题时跳过。模型返回的编号必须与当前笔记一致。
- [执行窗口](../../apps/desktop/src/plugins/operations/browser-inventory.ts)连续两次读到相同详情后才返回。发送时留在原页面，复查标题、正文、图片、账号和重复评论。每篇跳过的原因写入 comment_skipped 事件，在[调试记录](../../apps/desktop/src/plugins/operations/debug/records.tsx)和本次任务详情中展开查看。
- [控件检查](../../apps/desktop/src/plugins/operations/comment-dom.ts)区分不可见、结构异常和标签冲突。[执行器](../../apps/desktop/src/plugins/operations/browser.ts)只在许可前、文本一致且控件唯一并符合结构要求时，允许暂时隐藏的控件再接受一次只读检查。仍不可见或特征变化则跳过本条，许可后结果不明只核对原动作。
- [回执分级](../../plugins/operations/browser_failures.py)和[动作准入](../../plugins/operations/action_admission.py)允许其他笔记继续。相同笔记仍受待核对保护，已排队和正在执行的动作继续串行。账号、验证、额度与快速实测单次许可规则保留。[调试和计划汇总](../../plugins/operations/outcomes.py)区分确认、跳过和待核对。
- [旧记录处理](../../plugins/operations/execution/layout_holds.py)在主题库打开时匹配本地动作、命令、账号、目标与回执。可归属单条的旧暂停归档，不生成提交许可，不伪造人工确认。证据不足、跨设备迁移的暂停以及图文发布的保护保持原样。参见[用户指南](../user-guide.md)。

验证通过。桌面 Vitest 覆盖 browser-simulation、comment-dom、interaction-dom、browser、action-inspector、library-page、write-session、login-page 和 debug，14 个文件 186 项。桌面 npm run typecheck、修改文件 ESLint、git diff --check 和 python scripts/check --base HEAD 的 12 项检查通过。scripts/run_tests.sh 覆盖评论生成与评测、账号、调试授权、暂停恢复、备份、发布隔离、回执和工作流等 21 个文件 269 项。

早期记录显示两条网页动作都未提交，未取得失败现场截图。只读检查确认原主题的旧暂停已归档。延迟加载、控件暂时不可见和判断期间正文变化均在模拟网页验证，图文请求使用本地图片和模拟模型回执。未在真实网页验证发送。

## 评论框先展开再填写

用户随后提供两张截图，收起时文字与提示重叠，展开后可见「发送」和「取消」。旧流程在收起的可编辑段落中直接插入发帖用的段落，模拟页面的延迟展开和始终未展开两种情况均先复现失败。

- [浏览器执行](../../apps/desktop/src/plugins/operations/browser.ts)分开处理单次点击和只读轮询。最多等待 8 秒，确认同一评论区的发送和取消均显示。空框的发送按钮此时可以禁用。展开后重新定位并聚焦输入框，核对草稿、页面和控件后才填写纯文本。发送前仍需核对按钮可用、原文、许可与回执。
- 未展开和已有草稿分别记录原因，不覆盖原内容。桌面 15 个文件 196 项、后端评论相关 4 个文件 64 项通过，类型、ESLint、代码健康和差异检查通过。
- [离线 Chrome 演练](../../evals/operations_platforms/write-attempts.mjs)使用 `--chrome-comment-drift`，验证点击一次、页面延迟替换输入框、聚焦新编辑器、纯文本输入和一次模拟发送。许可前标签冲突时未写入，许可后控件变化时未点击发送。没有使用真实账号。

## 真实网页单步验证

2026-12-22，在开发版内嵌小红书打开一篇游戏笔记，结束人工接管，单独调用原有 `activate-comment`。记录到 `click` 命中 `div.not-active.inner-when-not-active`，随后焦点是 `p.content-input`。经过 8 秒轮询，原占位层仍覆盖编辑器中心，「说点什么…」仍在。原函数的 `opened: true` 只表示已调用点击。已复现未展开，尚未区分事件类型、实际目标和窗口焦点等因素。没有调用填字或提交步骤，临时测试入口已移除，worker.tsx 恢复到测试前的文件哈希。

## 原生鼠标点击

同一工作树内改用[评论入口](../../apps/desktop/src/plugins/operations/comment-entry.ts)驱动 Electron 内嵌网页。仅由页面返回入口中心，移动前后均检查目标、命中元素和缩放后的坐标，位置变化或遮挡时不按下鼠标。已展开时直接核对。取消无条件返回的 `opened: true`，只在 `comment-editor` 就绪后进入填写步骤。

开发版真实小红书笔记单步测试时已结束人工接管。新函数执行前占位提示存在，两个按钮中心均被遮挡，`ready=false`。执行后占位提示消失，输入区获得焦点，发送和取消按钮均能命中，`ready=true`。未在真实网页填写或发送。临时入口已移除，worker.tsx 文件哈希与验证前一致。

模拟测试的延迟展开、点击未展开和悬停后目标被遮挡三种情况均先在旧代码复现失败。改后桌面 15 个文件 197 项、类型检查、ESLint 和仓库 12 项检查通过。离线 Chrome 的 `--chrome-comment-drift` 页面仅响应真实鼠标左键按下事件，已验证正常模拟发送及许可前后控件异常。

## 发送后按账号和正文核对

用户在 17:05 运行的调试记录中，网页摘要已出现同文评论和「刚刚」，约 90 秒后仍为结果未知。只读复查的摘要中没有该评论。摘要未保留作者链接和元素结构，无法确定具体漏判条件。未改写历史结果。

- [评论页面](../../apps/desktop/src/plugins/operations/comment-dom.ts)在原帖按账号和完整正文匹配。允许头像和昵称同时链接到当前账号，缺少链接时比较当前账号的头像和昵称。发送后的评论编号只用于展示和回执冲突检查，其他评论可以折叠。发送前的防重和许可仍生效。同一账号在原帖的旧同文评论可能被认作本次结果。
- [回执](../../plugins/operations/execution/comment_receipts.py)对照原命令核实账号、笔记和正文。原窗口进入提交后的核对步骤后，[只读复查](../../apps/desktop/src/plugins/operations/browser-inventory.ts)也可确认结果。仅取得许可就断线时仍保留候选，不能证明发生过点击。
- 修改前桌面 3 项、后端 2 项先复现失败。修改后桌面 119 项、后端 101 项、类型检查、ESLint 和仓库 12 项检查通过。离线 Chrome 使用头像和昵称两个链接、无编号评论，核对成功且仅模拟发送一次。没有通过真实账号发评。

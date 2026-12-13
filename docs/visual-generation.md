# 杂志组图：AI 主视觉与精确中文排版

默认采用「清爽杂志与信息图」风格，通常 3–6 页。内容少时可以少于三页，不编造信息凑页。每篇最多生成两张 AI 主视觉，并共用一次额外尝试；文字、流程和对比内容由本地程序绘制。插画是概念示意，不代表真实截图或实测结果。

## 看实际样张

以下为演示稿，主视觉使用内置 imagegen 生成，文字与页面由项目中的 `visual_render.py` 合成；没有发布到平台。效果不是生图模型直接画中文。

| 封面 | 流程内页 | 对比内页 |
|---|---|---|
| ![封面](assets/visual-samples/page-1.webp) | ![流程页](assets/visual-samples/page-2.webp) | ![对比页](assets/visual-samples/page-3.webp) |

[完整主视觉](assets/visual-samples/agent-workflow-art.webp) · [页面文案](assets/visual-samples/storyboard.json)

## 使用

- 在「扩展工具」的工具能力中配置**生图模型**及**视觉分析模型**；模型与费用由已选择的提供方决定，系统不默默换供应商。
- 「生成待审图文」及日常内容生产默认配齐组图。主题计划可选择仅使用封面插件的本地模板。
- 手写稿打开「生成杂志组图」，保存当前稿件后点击「生成整套图文」。自动保存本身不生成图片、不调用模型。
- 整组预览后点击「应用整套组图（替换当前配图）」。手写稿只更新工作副本，正文与表格保留；已有内容原位更新，旧审核和排期失效，重新审核后再发布。
- 可以取消、重试未完成部分，或明确消耗一次生图重做某页主视觉。重做失败可恢复上一套；费用记录和尝试次数不会重置。
- 未配置模型、超时、额度不足或视觉检查不可用时显示具体原因并保留草稿。不会把基础封面当作成功的杂志组图。机器视觉检查不代表人工审核；人工确认和已有发布授权流程仍然生效。

## 成本、缓存与恢复

分页设计与视觉检查纳入原模型额度，调试仍遵循现有额度豁免。生图单独展示调用尝试、可用 Token 回执和费用信息；按张计费或未返回回执的提供方显示未知，不按零计算。图像生成的三次尝试上限在重试、服务重启和自动修订之间保留。

分页结果、AI 主视觉、已完成页面分别持久化。同一输入重开或重复点击不重做；改动文字而主视觉提示及模型配置不变时可复用原插画。撤回素材不会被缓存重新授权。旧异步结果不得继续应用到新执行代次、已取消任务或改动后的稿件。

单次生图外层等待上限为 360 秒；超时不意味着提供方已停止或不会计费。重试由用户明确触发并计入额外尝试。后台重启后旧任务显示中断，保留成果，等待手动重试。

## 实现与验收

- `visual_plan`：受限分页数据，完整可见文案进入事实检查；单页最多三个要点，总文案不超过 160 字，先校验排版再发起付费生图。
- `visual_provider`：复用已有生图供应商与 Profile 配置，不增加核心工具。图片保存在当前 Profile 生成缓存及现有授权素材库。
- `visual_jobs` / `visual_sets`：独立后台线程、执行代次、幂等请求、取消、恢复、单页重做和整套应用；不新增常驻后台进程。
- `visual_review`：使用已有辅助视觉模型检查实际合成图；组合变化后不能复用旧组合的通过记录。
- 私有 `/visual-sets` 接口提供创建、状态、取消、恢复及应用，沿用连接、Profile、业务和主题权限。应用使用现有草稿修订号或正式稿指纹。
- 验收包括 Python 回归、Desktop 交互、真实 macOS Electron 的组图应用和长文保留、类型检查及仓库检查。没有使用真实发布验收。

## 验收主视觉提示词

本次样张使用 **内置 imagegen**，原始图片压缩为 WebP 后保存在本目录。运行时提示词根据每篇文章生成，不会固定复用这张演示图。

```text
Use case: stylized-concept. Asset type: landscape editorial illustration to be composed under separately rendered Chinese typography in a high-quality Xiaohongshu knowledge carousel.
Primary request: visually explain an AI agent as a reliable, inspectable workflow rather than a magic chatbot.
Scene: an elegant sculptural system of three connected cobalt-blue modular blocks, translucent glass pathways, and a single vivid warm-orange inspection lens hovering over the final block. A few small ivory spheres moving through the system express tasks flowing through checkpoints.
Materials: matte ceramic, brushed anodized metal and frosted glass, subtle paper-grain backdrop.
Style: premium contemporary design magazine, refined physically plausible 3D still life, calm sophistication, precise visual hierarchy, no playful toy clutter.
Composition: wide landscape 3:2, central sculptural subject occupying 70 percent, generous clean cream margins, all important objects inside the central 80 percent so a wide crop remains intact.
Lighting: large soft studio daylight, delicate contact shadows, crisp details.
Palette: ivory #F7F5EF, cobalt #1748CA, orange #EF6B3F, charcoal accents.
Text: none. No text, letters, numbers, logos, watermarks, interfaces, charts, arrows with text, screenshots, fake real-world evidence or busy decorative background. Opaque background.
```

## 独立封面设计插件

运营版已内置并默认启用 `cover-designer` 的后台和桌面组件。打开稿件的「封面与审核 → 设计封面」，或写作草稿中的「设计封面」。点击「生成封面」后，Agent 根据标题、正文、受众和渠道选择样式。未配置生图服务时，插件使用自带模板。生成封面需要文本模型和视觉分析模型，上传成品保留原始图片。

「查看评审详情」展示各轮候选、分项评分、修改意见和最终选用原因。单封面按可读性、布局、主题贴合、风格一致性四项等权平均，每项满分 100 分。缺项或评分无效时，该版不能自动入选。关键文字被裁切、事实错误、侵权等严重问题会拦截该版本，高分和人工选用都不能绕过拦截。

| 没有必须修改的问题时 | 处理方式 |
| --- | --- |
| 90 分及以上 | 直接采用。留白、对齐等审美建议保留在详情中。 |
| 80 分至不足 90 分 | 先保留候选，剩余轮次允许时只优化一次排版，不再请求新底图。 |
| 低于 80 分 | 重新设计，低分版本不自动入选。 |

同一任务最多尝试三次，包含初稿。优化失败、没有改善或新版本被拦截时，选用同一任务中分数最高的合格版本，同分保留早一版。应用前重新核对稿件版本和素材授权。其他未被拦截的候选仍可人工选用。自动补封面遇到设计失败时可另建本地标题图，不能借此绕过严重问题或不可用的视觉检查。

审美建议以「视觉风格」存入当前业务的「运营经验」，初始状态为观察中，经采纳或指定试用后才用于指导设计。单封面选用不直接触发发布，稿件仍按主题审核策略单独判断，发布审核继续使用原有分项权重和门槛。「插件单封面：仅用本地模板」不会请求 AI 底图。

手动设计、手写稿提交、批量补封面以及杂志组图首页均使用插件。没有启用插件时，正文可以保存；重新启用后可在待审核列表选择「一键生成封面」。历史封面按原素材读取。

插件通过 `cover_generate` 接收绑定稿件版本的任务。运营端保管资产、授权、预算和应用记录，桌面扩展位置为 `operations.coverDesigner`。自动生成底图沿用主题每日张数额度；重用底图和本地排版不占生图张数。模型设计与视觉检查计入模型预算。

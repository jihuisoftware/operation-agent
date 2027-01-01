<a id="营运智能体"></a>
<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="apps/desktop/assets/icon-dark.png">
    <img src="apps/desktop/assets/icon.png" width="42" height="42" align="absmiddle" alt="">
  </picture>
  营运智能体
</h1>

<p align="center">
  <a href="#下载与试用">下载</a> · <a href="#核心功能">功能</a> · <a href="#支持的平台">平台</a> · <a href="#第一次使用">试写</a> · <a href="docs/user-guide.md">指南</a>
</p>

<p align="center">
  <img src="docs/assets/readme/operations-hero.svg" width="100%" alt="你定主题和目标，AI 按计划自动运营">
</p>

**营运智能体**是为店主、创作者和小团队打造的开源 AI 运营桌面应用。告诉助手你在做什么、想吸引谁，它会制定每日计划，选题、写稿、配图，并根据运营数据调整下一步工作。你可以只试写一篇，也可以授权助手按计划发布和互动。

<a id="下载与试用"></a>

<!-- desktop-downloads:start -->
<p align="center"><strong>下载营运智能体 · 轻量预览版</strong></p>

<p align="center">
  <a href="https://github.com/jihuisoftware/operation-agent/releases/download/mac-preview-v0.3.0/Operations-Agent-macOS-arm64.dmg"><img src="docs/assets/readme/download-macos.svg" width="280" alt="下载 macOS · DMG"></a>
  <a href="https://github.com/jihuisoftware/operation-agent/releases/download/windows-preview-v0.4.0/Operations-Agent-Windows-x64-Setup.exe"><img src="docs/assets/readme/download-windows.svg" width="280" alt="下载 Windows · EXE"></a>
</p>

<p align="center"><a href="https://github.com/jihuisoftware/operation-agent/releases/download/mac-preview-v0.3.0/Operations-Agent-macOS-arm64.dmg">macOS · DMG</a> · v0.3.0 · 471 MB · <a href="https://github.com/jihuisoftware/operation-agent/releases/download/mac-preview-v0.3.0/SHA256SUMS.txt">SHA-256 校验</a> · 未公证，可能被 macOS 拦截<br>
<a href="https://github.com/jihuisoftware/operation-agent/releases/download/windows-preview-v0.4.0/Operations-Agent-Windows-x64-Setup.exe">Windows · EXE</a> · v0.4.0 · 586 MB · <a href="https://github.com/jihuisoftware/operation-agent/releases/download/windows-preview-v0.4.0/SHA256SUMS.txt">SHA-256 校验</a> · 未签名，Windows 可能提示发布者未知</p>

<p align="center"><a href="https://github.com/jihuisoftware/operation-agent/releases">全部版本</a></p>
<!-- desktop-downloads:end -->

**安装与升级**　Windows 请选择 x64 安装向导，升级前请先[备份业务并退出旧版](docs/desktop-install.md#从旧版升级)。Windows 预览版需手动下载更新。Mac 从 0.1.1 升级需手动安装一次，0.3.0 起可在「设置 → 关于与更新」检查新版、下载并校验安装包。

**安装后先试写**　连接文字模型 → 输入主题和读者 → 打开第一篇草稿。无需登录小红书，试写不会发布。模型服务可能收费。[安装说明](docs/desktop-install.md) · [试写示例](#第一次使用) · [源码运行](#源码运行)

<a id="它能帮你做什么"></a>
<a id="日常使用"></a>
<a id="运营总览"></a>

<details>
<summary>查看运营总览截图</summary>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/operations-overview-dark.png">
    <img src="docs/assets/readme/operations-overview.png" width="90%" alt="运营总览中的今日安排、执行进度与待处理事项">
  </picture>
</p>

</details>

## 核心功能

<p align="center">
  <a href="#制定计划"><img src="docs/assets/readme/nav-plan.svg" width="23%" alt="制定计划"></a>
  <a href="#安排发布"><img src="docs/assets/readme/nav-publish.svg" width="23%" alt="自动发帖"></a>
  <a href="#互动复盘"><img src="docs/assets/readme/nav-comment.svg" width="23%" alt="自动评论"></a>
  <a href="#数据分析"><img src="docs/assets/readme/nav-analysis.svg" width="23%" alt="数据分析"></a>
</p>

<a id="制定计划"></a>

### 🗓️ 制定计划

<table>
  <tr>
    <th width="50%">自己制定</th>
    <th width="50%">对话制定</th>
  </tr>
  <tr>
    <td valign="top">在「工作计划 → 调整每日安排」填写主题、读者和目标，选择工作方式。</td>
    <td valign="top">在业务对话里说出你的目标和要求，让运营助手生成计划，再和它一起调整。</td>
  </tr>
  <tr>
    <td><a href="docs/assets/readme/plan-manual.png"><img src="docs/assets/readme/plan-manual.png" width="100%" alt="自己制定计划，填写内容方向、主要读者和目标，选择工作方式"></a></td>
    <td><a href="docs/assets/readme/plan-dialogue.png"><img src="docs/assets/readme/plan-dialogue.png" width="100%" alt="对话制定计划，助手将要求拆成分时段任务并展示今日计划"></a></td>
  </tr>
</table>

确认启用后，助手按计划执行。打开「今日安排」就能查看每项任务的进度。遇到需要你决定的事项，可以修改要求、批准、跳过或自己接手。

[在对话中管理运营](docs/user-guide.md#在对话中管理运营) · [查看计划与调整记录](docs/user-guide.md#今日计划与运营经验)

<a id="安排发布"></a>

### 📅 自动发帖

助手按计划选题、写稿、配图。小红书图文通过审核后，它会按账号排期自动发布，并核对发布结果。你可以设置审核通过后等多久再发、每天最多发几篇。改稿后需要重新审核。

<p align="center">
  <a href="docs/assets/readme/auto-publish.png"><img src="docs/assets/readme/auto-publish.png" width="80%" alt="账号发布排期，可设置审核后的延迟时间和每日上限，查看已排期的稿件"></a>
</p>

[设置审核和排期](docs/user-guide.md#准备一篇有依据的内容) · [查看图文样张](docs/visual-generation.md#看实际样张)

<a id="研究选题"></a>

<details>
<summary><strong>助手怎么找资料、选题和做封面？</strong></summary>

#### 🔍 经营研读与智能选题

- **采集资料**　按关键词搜索公开内容，读取指定网页和 RSS 订阅，去重、归类并保留原文出处。源码开发版还能在同址长文修订后核对哪些段落沿用了上版的整理结果。
- **根据新信息调整计划**　开启行业分析后，助手会结合读者提问、近期表现和新资料提出选题，并可在预算内调整尚未开始的任务。你可以查看原安排、改动和理由。
- **给下一篇定方向（源码开发版）**　在「发布记录」[补录经营指标](docs/user-guide.md#从原发布记录登记经营指标)，系统会核对原稿和账号。到「选题管理」查看表现，选择继续深挖、换个角度或减少同类。可随时撤回，已指定的题目和稿件保持不变。
- **按发布周复盘（源码开发版）**　在经营目标里选定指标和提醒日。「今日安排」按主题列出待核对的作品，本周和上周都能按发布周口径[批量登记读数](docs/user-guide.md#批量登记经营指标开发版)，预览后一次确认。遇到冲突，可[核对采样明细](docs/user-guide.md#核对采样明细和补充新读数开发版)并补充实际的新读数。在「每周经营判断」可核对引用读数，撤回不再适用的建议。
- **发现并试用新平台**　从公开资料中了解读者常去哪里、适合发什么。你决定是否入驻。暂未接入自动发布的平台可以先准备样稿，你发布后再登记作品链接和观察指标。

[了解平台试运营](docs/user-guide.md#发现和试用新平台)

<a id="创作图文"></a>
<a id="看看成品"></a>

#### 🎨 图文创作与封面设计

- **起草笔记**　输入主题和目标读者，先试写一篇，或让助手按每日计划准备新稿。标题、正文和配图都能修改。
- **制作封面和组图**　使用实拍素材或封面模板。配置生图和视觉分析模型后，还可以把长文排成多页图文。
- **让封面延续栏目风格**　保存品牌语气、配色和构图偏好，记录选用某版封面的理由。发稿前用九宫格预览新封面和同账号、同主题的近期作品。

[看示例草稿](docs/assets/readme/desktop-writing.png) · [预览主页九宫格](docs/user-guide.md#看看稿件放到主页是什么样)

</details>

<a id="互动复盘"></a>

### 💬 自动评论与留言跟进

<table>
  <tr>
    <th width="50%">主动评论</th>
    <th width="50%">留言跟进</th>
  </tr>
  <tr>
    <td valign="top">单独授权后，助手会查找相关的小红书笔记，结合原文和你已确认的知识发表评论。没有合适的内容就跳过。</td>
    <td valign="top">查看读者留言、拟回复和建议依据。你可以修改答复、审核通过或退回方案，也可以接手对话，暂停自动处理。</td>
  </tr>
  <tr>
    <td valign="top"><a href="docs/assets/readme/auto-comment.png"><img src="docs/assets/readme/auto-comment.png" width="100%" alt="主动评论执行记录，展开查看核对账号、准备互动、提交和核对结果的步骤"></a></td>
    <td valign="top"><a href="docs/assets/readme/comment-followup.png"><img src="docs/assets/readme/comment-followup.png" width="100%" alt="留言跟进界面，查看小红书评论、编辑待审答复、审核方案或人工接手对话"></a></td>
  </tr>
</table>

小红书私信由你手动接收并逐条确认发送。

[处理评论和私信](docs/user-guide.md#处理评论私信和关注通知)

<a id="数据分析"></a>

### 📊 数据分析与效果复盘

- **看今日成果**　在「运营总览」查看采集、发帖和互动数量，找到需要人工处理的留言和待核对的发布结果。
- **看趋势**　查看公开资料中的高频词和需求变化。导入 CSV 或 Excel 表格后，还可以对比不同周期的订单、咨询和转化数据。
- **看日报，比较稿件效果**　日报汇总当天成果、待办和 AI 用量。复盘时比较同平台、同口径的指标，查看每个数字来自哪篇稿件。数据不足时，助手会标明还缺什么。
- **决定哪些做法留到下次**　在「偏好与经验」里选「今天试一次」，让指定任务尝试新写法。样本不足可以「继续观察」，确认长期采用时再选「以后都这样」。

<p align="center">
  <a href="docs/assets/readme/data-analysis.png"><img src="docs/assets/readme/data-analysis.png" width="90%" alt="运营总览中的今日成果、待处理事项、最近执行、数据与行业分析和每日运营安排"></a>
</p>

[数据分析与行业分析](docs/operations-reference.md#数据分析与行业分析) · [查看日报与复盘](docs/user-guide.md#看懂执行结果)

## 支持的平台

| 平台 | 研究与拟稿 | 互动与收件 | 发布 |
| --- | --- | --- | --- |
| 小红书 | 支持 | 接收通知、回复、授权后主动评论，私信逐条确认 | 图文审核通过后按账号排期 |
| 知乎 | 支持 | 接收通知、回复 | 手动 |
| 微博 | — | 手动接收通知 | 手动 |
| B 站、微信公众号后台、抖音 | 支持 | 手动 | 手动 |
| 自定义网站 | — | 手动浏览 | 手动 |

源码开发版可为微博、B 站、抖音、微信公众号后台和已添加的 HTTPS 网站分别开启[定时收件](docs/user-guide.md#其他平台定时收件开发版)。需先核实站内账号。按计划读取已授权的通知，无法确认栏目时保留待核对提示。可单独授权[为新评论自动拟稿](docs/user-guide.md#为新评论自动拟稿开发版)。能核实账号和原评论时，还可试用[逐条批准网页回复](docs/user-guide.md#逐条批准网页回复开发版)。以上开发版能力目前只完成了离线联测。

开发版还可试用[跨平台分发与数据回收](docs/user-guide.md#跨平台分发与数据回收开发版)。逐稿选择已核实的目标账号，立即或定时发布图文、MP4 视频。可选在首次核实作品后 1 小时及 24 小时读取公开计数。目前仅在六种合成站点页面完成联测。

在「运营平台」查看账号状态与已接入的操作。数据分析可使用已采集的资料和你导入的业务表格。[查看各平台收件与授权说明](docs/user-guide.md#处理评论私信和关注通知)

<details>
<summary>如何添加其他网站？</summary>

可以把常用的网站加到「运营平台」，在同一个窗口切换浏览。

**第一步**　打开「运营平台」，点击右上角红框中的「＋ 添加平台」。

<p align="center">
  <a href="docs/assets/readme/add-platform.webp"><img src="docs/assets/readme/add-platform.webp" width="100%" alt="运营平台列表，红框标出列表右上角的添加平台按钮"></a>
</p>

**第二步**　输入平台名称或网址，例如「豆瓣」或 `douban.com`，核对后点击「确认添加」。

<p align="center">
  <a href="docs/assets/readme/add-platform-dialog.png"><img src="docs/assets/readme/add-platform-dialog.png" width="55%" alt="添加平台弹窗，输入平台名称或网址后点击确认添加"></a>
</p>

公开预览版 v0.3.0 支持在「运营画面」中手动登录和浏览。

**源码开发版**还可以在已添加的 HTTPS 网站上[查找写作入口并示范草稿页](docs/user-guide.md#在自定义网站学习草稿页开发版)。助手会标出候选入口。你打开空白页示范后，还要在两份独立的空白页上验证。验证后可按标题查找本主题的公开普通草稿，也可选用本站训练稿。预览并单独确认后才能填写，发布仍由你完成。

通用收件找不到列表时，可以[示范网站的评论通知页](docs/user-guide.md#教助手识别自定义网站的评论通知开发版)。验证两次后，按页预览并确认接收。新评论进入「消息处理」。可以手写回复，也可以在接手前请助手拟稿。常见问题可单独[记住本站答复](docs/user-guide.md#记住和复用本站答复开发版)。复核后可[回到网站标出原评论](docs/user-guide.md#回到网站核对原评论开发版)，再自行发送。 如果手动发送后结果不明，可[登记尝试并核对本人回复](docs/user-guide.md#手动回复后登记核对开发版)。

网站改版后，即使原编辑页或评论列表打不开，也能从本站首页管理已学规则。草稿和每个评论栏目各保留最多三种已验证的历史版式。选定版式回退后，需要在两个新页面分别验证。

源码开发版支持从「选题管理」[查看依据并试写](docs/user-guide.md#从候选选题进入写作训练室开发版)。可以先用候选的原始资料试写，正式写稿的题目保持不变。在「运营资料 → 采集来源」可跨页选材，带到[写作训练室](docs/user-guide.md#用写作训练室反复试写和批改)。核对网站账号后，可以按本站编辑区的用途和长度提示试写。选中的训练版本可以撤回，实际填写需要单独确认。

</details>

<a id="第一次使用"></a>

## 快速开始

[获取桌面应用](#下载与试用) → 连接 AI → 试写并检查草稿 → 设置每日计划与授权 → 查看运营日报。界面使用简体中文。

### 先试写一篇，无需登录小红书

1. **连接 AI。** 在「设置 → AI 服务」选择文字模型，按提示登录或填写服务密钥。[查看配置说明](docs/user-guide.md#1-连接一个-ai-模型)
2. **写下要求。** 在欢迎页点「先试写一篇」，填写主题和读者。已有运营计划时也可以进入「工作计划 → 调整每日安排」。例如，你可以这样写。

   > 给【目标读者】写一篇关于【主题】的图文，帮他们解决【具体问题】。用一个真实例子讲清楚做法，把还需要我确认的事实单独列出来。

3. **点「试写一篇」。** 只调用文字模型，可能产生费用。试写不会发布、联系读者或开启每日运营。

4. **点「打开试写草稿」。** 改一个标题，补一条核实过的信息和来源。以后可以从「内容作品 → 草稿」继续编辑。

<a id="工作方式"></a>

### 选择助手的工作方式

点「介绍我的业务」或「我的业务 → 新建业务」，告诉助手你在做什么、想吸引谁。进入「工作计划 → 调整每日安排」，核对工作方式、时段、每日目标和预算，再点「开始运营」。

- **内容助手**　助手找资料、选题、写草稿。你审阅草稿，需要发布或互动时再授权。
- **半自动运营**　助手准备稿件、整理已收到的消息并建议回复。你逐篇确认发稿，逐条确认回复。
- **自主运营**　助手按已有审核策略排期，可主动评论，并在授权范围内使用已核实的固定答复。你设定预算和审核规则，处理存疑问题。

需要发布或互动时，先在「运营平台」登录并核对账号。批准选题和审核发稿是两步，确认选题不会直接发帖。

[设置每日计划](docs/user-guide.md#3-检查计划再决定是否开始) · [管理业务与主题](docs/user-guide.md#管理多个业务与主题)

<a id="你可能想知道"></a>

## 常见问题

**切换业务后，旧任务和账号怎么处理？**　一个业务可以有多个主题，共用一段主对话。同一时间只运行一个业务。切换后，旧业务停止领取任务，稿件、对话和经验仍可查看。「运营总览」会显示停排、撤销和待核对的数量。平台沿用当前登录，换号后按实际账号重新确认受影响的发布安排。[管理业务与主题](docs/user-guide.md#管理多个业务与主题)

**想知道任务为什么停了，去哪里看？**　在「运营总览」打开「待处理事项」。如果任务失败，在「任务与执行记录」展开具体步骤，查看错误和截图。看到「结果待核对」时，先查原记录，避免重复发稿或回复。

源码开发版还可在「运营总览 → 业务运行汇总」打开「跨日待核对」。网站手动回复和通知的未决步骤会按原消息归集，点开即可核对。网页草稿填写未确认或公开页出现差异时，可按网站查看往日记录，在原账号下[登记或撤销人工核对](docs/user-guide.md#在自定义网站学习草稿页开发版)。可按地址编号核实改文、署名变化和同文多地址。核对不会重复填写或发布。

**定时发布时能合上电脑吗？**　请保持电脑唤醒、应用和后台运行、平台账号在线。经营研读可在当天运营时段内按条件补跑。已审核、已排期的小红书图文因睡眠或网页超时暂停后，确认未提交且符合恢复条件时可自动继续一次。结果不明时只核对原记录，请勿重复发布。[查看恢复条件](docs/user-guide.md#常见问题)

**每天会花多少钱？**　在「设置 → 用量与费用 → 预算设置」限制每日 AI 用量。Token 是模型计算文字用量的单位，用量上限不能保证固定费用。写稿、搜索和生图按所选服务计费。生成杂志组图还需配置生图和视觉分析模型。

源码开发版可在「最近执行」中[核对单次任务和同批次的消耗](docs/user-guide.md#看懂执行结果)，查看专用助手的会话轮次和工具调用，还可以比较不同批次的完成率、新增与复用数量、成稿检查和每次完成的消耗。费用以已获得的回执为准，缺少价格时会标明待核对。

**资料和草稿存在哪里？**　主要保存在你的电脑上。使用外部 AI 服务时，相关输入会发给该服务。误删的业务、主题、作品和资料可在「设置 → 回收站」恢复，保留 30 天。[删除与恢复](docs/user-guide.md#删除与恢复) · [备份整个业务](docs/user-guide.md#存储管理与业务备份)

<a id="关注项目"></a>
<a id="社区与支持"></a>

## 一起改进营运智能体

遇到问题时，可在「设置 → 关于与更新 → 反馈问题或建议」选择环节、填写描述并复制，再到 GitHub 提交。不会自动上传日志或账号信息。

**你最想把哪件日常工作交给助手，哪一步一定要自己把关？** 欢迎在 [Issues](https://github.com/jihuisoftware/operation-agent/issues) 说说你的场景。分享前请隐去账号和顾客信息。

如果项目对你有帮助，欢迎点亮 **⭐ Star**。想在新版本发布时收到提醒，点击 **Watch → Custom → Releases** 并保存。

[使用指南](docs/user-guide.md) · [写稿与编辑](docs/writing-editor.md) · [封面与配图](docs/visual-generation.md) · [更多常见问题](docs/user-guide.md#常见问题)

<a id="开发与许可"></a>
<a id="本地运行服务端和桌面端"></a>
<a id="打包并分发-macos-应用"></a>

## 源码运行

[v0.5.0 本地交接](docs/desktop-development.md#本机交接安装包与开发增量)说明如何分别准备试用安装包和开发源码。验收进度见[开发交接记录](docs/handoffs/2027-01-01-operations-v050.md)，历史基线见[v0.4.0 源码交接](docs/handoffs/2026-12-22-operation-handoff.md)。各平台已发布的版本见[下载与试用](#下载与试用)。

想了解业务交接、每日计划和平台试运营的设计目标，可以查阅[自主运营升级计划](docs/operations-agent-upgrade-plan.md)。

[macOS 本地运行](docs/desktop-development.md#本地开发) · [Windows x64 开发与验证](docs/windows-development.md) · [跨平台打包](docs/desktop-development.md#跨平台测试包) · [Mac 签名与公证](docs/desktop-development.md#打包并分发-macos-应用) · [运行参考](docs/operations-reference.md) · [代码地图](docs/code-map.md) · [贡献指南](CONTRIBUTING.md)

## 许可证

本项目基于 Nous Research 的 Hermes Agent 开发，遵循 [MIT 许可证](LICENSE)。第三方依赖与独立技能遵循各自的许可证。

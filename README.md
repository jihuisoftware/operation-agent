<a id="营运智能体"></a>
<h1 align="center">营运智能体</h1>

<p align="center">
  <strong>一个人，也能有自己的 AI 运营员工</strong>
</p>

<p align="center">
  <a href="#研究选题">🔍 选题</a> · <a href="#创作图文">🎨 创作</a> · <a href="#安排发布">📅 发布</a> · <a href="#互动复盘">💬 复盘</a>
</p>

营运智能体是为一人公司、店主和独立创作者打造的**开源小红书 AI 运营助手**。你定方向和预算，开启每日计划，AI 就能帮你找选题、写图文、做封面。获得授权后，它还能按计划发稿、跟进评论。

<p align="center">
  <a href="#看看成品"><strong>看一篇成品</strong></a> · <a href="#下载与试用"><strong>下载与试用</strong></a> · <a href="docs/desktop-development.md#本地开发">源码运行</a>
</p>

![营运智能体 · 把顾客的提问，写成好看的图文。选题、写稿、设计封面、安排发布。](docs/assets/readme/hero.jpg)

<p align="center"><sub>Mac 桌面预览版 · Windows 验证中 · 简体中文</sub></p>

<a id="它能帮你做什么"></a>
<a id="日常使用"></a>

## 你忙着做生意，谁来更新小红书？

**把每天重复的运营工作交给 AI，把关键决定留给自己。** 介绍你的业务，保存好品牌语气和写作偏好。第二天打开应用，就能接着昨天的对话看计划、改稿子、查结果。

比如，你经营一家社区咖啡店。这个星期，已经有三位顾客问了同一个问题。

<a id="研究选题"></a>

### 🔍 智能选题 · 顾客今天问，明天就有内容写

> 「怕酸，第一包咖啡豆怎么选？」

把这句话告诉助手，它就能围绕真实需求准备选题。开启行业分析后，AI 还会参考公开讨论和近期内容表现，调整当天的工作计划，并告诉你为什么值得先写这篇。

<p align="center">
  <a href="docs/assets/readme/task.png"><img src="docs/assets/readme/task.png" width="570" alt="等我决定：要把原定的新品介绍换成选豆指南吗？店主可以修改要求、批准执行、跳过或接手"></a>
</p>

**一句话就能改计划。** 直接说「先写选豆指南，新品介绍往后放一天」。需要你拍板的事集中在「等我决定」，其余待执行和人工接手的任务在「接下来与跟进」里一目了然。

[看 AI 如何安排一天的工作](docs/user-guide.md#今日计划与运营经验) · [用对话调整计划](docs/user-guide.md#在对话中管理运营)

<a id="看看成品"></a>
<a id="同一个问题三种封面"></a>
<a id="创作图文"></a>

### 🎨 图文创作 · 一句话起稿，写出你的风格

从标题、正文到封面和内页，在一个桌面应用里完成。想让笔记读起来像你本人？把平时跟顾客说话的方式也告诉它。

> 像我在柜台跟客人聊天那样，写三句新手买豆时能直接问出口的话。

**同一个问题，三种封面**

<p align="center">
  <a href="docs/assets/readme/cover.jpg"><img src="docs/assets/readme/cover.jpg" width="32%" alt="实拍封面，木桌上的三杯咖啡，上方是白字标题"></a>
  <a href="docs/assets/readme/memo.png"><img src="docs/assets/readme/memo.png" width="32%" alt="手写封面，荧光笔标出第一包咖啡豆"></a>
  <a href="docs/assets/readme/doodle.png"><img src="docs/assets/readme/doodle.png" width="32%" alt="涂鸦封面，粉色线条和小熊围绕标题"></a>
</p>

用实拍让老顾客一眼认出你的店，用手写或涂鸦把「新手问答」做成每周一期的固定栏目。**点图看大图。**

#### 三张图，让读者进店就知道怎么问

<p align="center">
  <a href="docs/assets/readme/guide.png"><img src="docs/assets/readme/guide.png" width="32%" alt="第 1 页，怕酸，买豆时怎么说？咖啡豆实拍配一句开场白"></a>
  <a href="docs/assets/readme/steps.png"><img src="docs/assets/readme/steps.png" width="32%" alt="第 2 页，站在柜台前，先聊口味，再说冲法，最后问小包装"></a>
  <a href="docs/assets/readme/compare.png"><img src="docs/assets/readme/compare.png" width="32%" alt="第 3 页，喜欢黑咖啡和喜欢加牛奶的人可以分别怎么问"></a>
</p>

上面的封面和内页由应用排版，使用实拍照片和演示文案。做封面可以选本地模板，自动生成杂志组图还需配置生图和视觉分析服务。[了解配图方式](docs/visual-generation.md)

#### AI 打底，你来定稿

[![正文编辑器，演示稿中高亮了“比起记住一串产区名字，说出你喜欢的味道更管用”](docs/assets/readme/editor.png)](docs/assets/readme/editor.png)

把开头换成今天在店里听到的原话，补上自家在售的豆子。保存「多用顾客的原话，少讲术语」这条偏好，下次写稿就不用再交代一遍。[看看怎么编辑和保存草稿](docs/writing-editor.md)

<a id="安排发布"></a>

### 📅 定时发布 · 忙着招呼顾客，也能按时发笔记

**你定发布时间，AI 负责排期和执行。** 提前登录账号，设好发布时段和每日上限，审核通过的稿件就能按计划发布。发之前，还能[预览主页九宫格](docs/user-guide.md#看看稿件放到主页是什么样)，看看新封面和最近八篇笔记搭不搭。

想先自己把关，还是让 AI 按规则执行？在「工作计划 → 调整每日安排」选一种工作方式。

| 工作方式 | 助手负责 | 你来决定 |
| --- | --- | --- |
| 内容助手（默认） | 找资料、选题、准备草稿 | 什么时候开启发布和互动 |
| 半自动运营 | 准备稿件、收取评论和私信 | 逐条确认发稿和回复 |
| 自主运营 | 按审核策略排期、处理已授权的互动 | 设置授权范围，逐条确认私信 |

默认只准备稿件。批准选题后，发布仍需按你的审核规则执行。定时发布期间，请保持电脑唤醒、应用和后台运行、平台账号在线。[设置每日计划和发布权限](docs/user-guide.md#3-检查计划再决定是否开始)

<a id="互动复盘"></a>

### 💬 互动复盘 · 下一篇选题，就在评论里

「平时都喝拿铁，买哪种豆子好？」一条评论，既是一次顾客咨询，也是下一篇选豆指南的开头。

- **答应顾客的事，有地方追踪。** 开启互动后，AI 可以帮你拟回复。答应稍后查库存的事会留在「待跟进」里，你随时可以接手。
- **哪种封面更受欢迎，用数据看。** 在「日报与复盘」里对比同一平台上实拍和手写两篇笔记发布后 24 小时的收藏数。数据少就继续观察，有把握后再把有效做法存进「偏好与经验」。

[处理评论和私信](docs/user-guide.md#处理评论私信和关注通知) · [查看日报与复盘](docs/user-guide.md#看懂执行结果)

## 下载与试用

**先看一篇成品，再用自己的生意试一篇。** 项目目前处于桌面开发预览阶段，[GitHub Releases](https://github.com/jihuisoftware/operation-agent/releases) 暂无公开安装包。想在发版时收到通知，点仓库顶部的 **Watch → Custom → Releases** 并保存。

| 你想怎么开始？ | 从这里进入 |
| --- | --- |
| 先看效果，免安装 | [看咖啡店演示截图](docs/assets/readme/coffee-demo.png) · [看封面和内页](#看看成品) |
| 已有 Mac 测试包 | 点「体验咖啡店演示」，换封面、改正文、模拟审核。无需配置 AI 服务，退出后演示重置 |
| 直接跑源码 | [Mac 本地运行](docs/desktop-development.md#本地开发) · [Windows x64 开发与验证](docs/windows-development.md) |

<a id="第一次使用"></a>

### 第一句话怎么说？从顾客最常问的问题开始

把下面的业务、读者和问题换成你自己的，复制到「先试写一篇」里，就能拿到一份可编辑的文字草稿。

```text
我经营一家社区咖啡店。
给第一次买手冲豆、又怕酸的客人，
写一篇小红书选豆指南。
语气像店员在柜台跟客人聊天。
给出三句进店就能问的话，再拟个标题。
```

**无需登录小红书，不会自动发布或开启每日运营。** 试写只调用文字模型，需要消耗token。

1. **连接 AI 服务。** 在「设置 → AI 服务」选择服务，按提示登录或填写服务密钥。[查看设置说明](docs/user-guide.md#1-连接一个-ai-模型)
2. **粘贴你的要求。** 在欢迎页点「先试写一篇」，也可以进入「工作计划 → 调整每日安排」。
3. **点「试写一篇」。** 完成后点「打开试写草稿」，修改标题和正文，补充真实来源。以后可以在「内容作品 → 草稿」里接着写。

<p align="center">
  <a href="docs/assets/readme/simple-plan.png"><img src="docs/assets/readme/simple-plan.png" width="560" alt="简易运营计划，单篇试写和每日运营分别操作"></a>
</p>

<details>
<summary>复制试写示例 · 花店店主与摄影创作者</summary>

**花店店主**

```text
给第一次买花送人的新手写选花指南。
结合预算、场合和朋友的喜好，
列出三句进店就能问的话。
别虚构价格。
```

**摄影创作者**

```text
为什么在窗边拍人像时脸是黑的？
写一篇手机拍照教程，用同一扇窗举例，
让读者跟着做一次对比。
```

</details>

想每天收到新草稿时，再核对每日目标和预算，点「开始运营」。[完整上手指南](docs/user-guide.md#第一次使用)

## 你可能想知道

**支持哪些平台？**　目前网页自动发布以小红书为主。可以保存多个业务，同一时间只运行一个。切换业务时，旧业务停止领取新任务，发布前请核对当前登录账号。

**电脑需要一直开着吗？**　预约发布或执行网页任务时，电脑需保持唤醒，应用和后台持续运行，平台账号保持登录。遇到「结果待核对」，先查发布记录，避免重复发送。

**怎么控制费用？**　AI 写稿、搜索和生图按所选服务计费。「设置 → 用量与费用 → 预算设置」可以限制每天的 AI 用量，实际金额取决于服务商的价格。

**草稿和资料存在哪里？**　主要保存在你的电脑上。使用外部 AI 服务时，相关输入会发给该服务。误删的业务、主题、作品和资料可在「设置 → 回收站」恢复，保留 30 天。[删除与恢复](docs/user-guide.md#删除与恢复) · [更多常见问题](docs/user-guide.md#常见问题)

<a id="关注项目"></a>

## 一起做一个更懂你生意的 AI 运营助手

如果你也想把每天想选题、赶稿子的时间省下来，欢迎点一下 **⭐ Star** 支持营运智能体。

**你最想把哪件事交给 AI？** 欢迎把真实场景写进 [Issues](https://github.com/jihuisoftware/operation-agent/issues)。比如「我开花店，每周都要回答怎么养花，想把常见问题整理成一周的选题」，但请隐去顾客信息。

[订阅发版提醒](#下载与试用) · [查看代码地图](docs/code-map.md) · [参与开发](CONTRIBUTING.md)

---

<a id="开发与许可"></a>
<a id="本地运行服务端和桌面端"></a>
<a id="打包并分发-macos-应用"></a>

<details>
<summary>开发者入口与图片来源</summary>

[Mac 本地运行](docs/desktop-development.md#本地开发) · [Windows 开发](docs/windows-development.md) · [跨平台打包](docs/desktop-development.md#跨平台测试包) · [Mac 签名与公证](docs/desktop-development.md#打包并分发-macos-应用) · [运行参考](docs/operations-reference.md) · [代码地图](docs/code-map.md) · [贡献指南](CONTRIBUTING.md)

摄影作品来自 [Nathan Dumlao](https://unsplash.com/photos/cup-of-latte-on-table-Ic8RmXGyfNc) 和 [Anastasiia Chepinska](https://unsplash.com/photos/brown-coffee-beans-on-brown-wooden-table-lcfH0p6emhw)，按 [Unsplash 许可](https://unsplash.com/license)使用。截图取自桌面应用的实际组件，内容为演示数据，未发布到平台。

</details>

## 许可证

本项目基于 Nous Research 的 Hermes Agent 开发，遵循 [MIT 许可证](LICENSE)。第三方依赖与独立技能遵循各自的许可证。

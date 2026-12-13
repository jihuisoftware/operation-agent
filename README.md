<p align="center">
  <img src="apps/desktop/assets/icon.png" width="80" alt="营运智能体应用图标" />
</p>

# 营运智能体

营运智能体是一款给创作者、店主和运营团队用的中文桌面应用。告诉它你想写什么、写给谁，它就能围绕主题找资料、拟选题，准备一篇带配图的草稿。默认由你审稿、系统按账号时段排期，发布后它还会核对平台上的结果。

**同一时间只运营一个业务。** 新建或恢复业务后，旧业务停止领取任务。平台继续使用当前登录的账号，原业务的稿件、历史对话和经验可以随时查看。

在「计划与经验」查看今日任务、改排要求和处理审核，也能保存长期偏好、采用行业或视觉经验。启用行业分析后，Agent 可以从公开资料中提出新平台候选。运营人员同意入驻并注册登录后，系统按平台已支持的能力准备试运营内容。勾选「随便逛逛」会在既有采集额度内浏览公开信息。

在「今日计划」里，先看「等我决定」。启用行业分析后，Agent 会结合资料、公开提问和指标调整未开始的工作。首次研读后若出现新证据，每个主题每天最多再研读一次，每次最多调整三项，沿用现有模型额度。展开任务的「调整记录」可以查看原要求、修改原因和依据。保存修改后再批准，已由你处理的任务将保留你的决定。

从计划里的稿件可以打开审核、排期或发布回执。点「人工接手」后由运营人员跟进，办结时保留处理记录。互动页的「等我确认」集中显示需要核实的事实，「待跟进」保留承诺过的后续答复。

在「运营经验」可以设置适用主题、有效期、封面选择理由和试验的对照稿件。点击「今天试一次」后，经验只供分配到的任务使用。复盘会对比同平台、同指标口径的数据。样本不足时继续观察。开启资料采集与行业分析后，「运营平台」里的候选可以继续研究，使用现有采集和模型额度。

「计划与经验」还会列出当前业务各主题的优先原因和近两周的指标变化。首次计划、改排、待确认事项和日报通过桌面提醒，断开后可在同一轮运营内补发。平台暂时只能人工发布时，在试运营样稿下登记公开作品链接，再填写观察日期、数值和统计口径。

展开「调整记录」可以比较候选方案及预估收益、紧迫度、成本和风险。近期反复失败或人工多次纠正时，新的自动改排会提请确认。「运营经验」会提示资料时效和相反意见。试运营默认每个主题七天内最多占用一篇常规稿额度，到期可续期。

在运营计划中可分别选择接收和处理通知的平台与来源。私信结果不明时，可在「互动 → 私信」点击「只读核对原会话」，或填写依据登记人工核对结果。两种操作均不会重新发送。

**当前为 macOS 开发预览版，界面为简体中文。** 网页自动发布主要面向小红书。你也可以先写稿、整理资料，等需要发布或处理互动时再登录平台账号。Windows x64 正在验证中。

[准备第一篇稿件](#第一次使用) · [完整使用指南](docs/user-guide.md) · [从源码运行](#本地运行服务端和桌面端)

## 它能帮你做什么

**把零散资料变成下一篇选题。** 例如，你经营一家社区咖啡店，想给刚开始手冲的客人写一篇选豆指南。可以让它按关键词收集资料，到「资料」查看原文和出处，把值得反复参考的内容留下。经营多个品牌或栏目时，可以为每个主题分别保存资料、稿件和计划。

**把选题做成可以审阅的图文。** AI 根据已有资料写正文，还能把步骤、要点和对比整理成一组配图。你可以改标题、重写一段话、替换封面，也可以从空白文档自己写，草稿会自动保存。生成杂志组图需要配置生图和视觉分析模型。

| 图文样张 · 封面 | 流程内页 | 对比内页 |
| --- | --- | --- |
| ![演示稿的杂志封面](docs/assets/visual-samples/page-1.webp) | ![用分步图解呈现流程的内页](docs/assets/visual-samples/page-2.webp) | ![将两种做法并列对照的内页](docs/assets/visual-samples/page-3.webp) |

**定好时间，发布后也能查到结果。** 默认先审稿，再安排发布。排期后可以查看时间或取消预约，修改稿件后需要重新审核。想看看发布进行到哪一步，可以打开「运营画面」。首页出现「结果待核对」时，系统会在调度和桌面执行器可用时自动回到网页核对，无需为了确认结果再发一遍。

**把需要你回复的消息集中起来。** 在「互动 → 消息处理」里看评论和关注通知。已授权的问题有多种冲突答复时，会交给人员确认。小红书私信单独从「互动 → 私信」手动接收。发送需要另外授权，并逐条核对已确认的答复。网页无法确认账号、会话或原消息时，请直接在平台处理。回到首页能看到哪些消息还需要你处理，以及当天完成了哪些工作。

## 第一次使用

如果已经拿到 macOS 测试安装包，打开应用后，可以先用一个小主题试做第一篇稿件。

1. **连接模型。** 打开「设置 → 模型」，添加你使用的 AI 服务并选择模型。
2. **写下主题和读者。** 在「首页 → 快速开始」填入具体目标，也可以展开「从模板找灵感」，选一个示例再改写。例如：“给第一次买手冲豆的客人写一篇选购指南，介绍浅烘和深烘的口味差别。”需要只准备稿件时，在「日常操作」中把工作方式选为「准备内容」。
3. **开始准备。** 在「业务与主题」打开运营计划，确认后在任一页签点击「开始运营」。启用的功能和每日数量可在「日常操作」调整。如果还想补资料，可以先选「保存，稍后开始」。
4. **打开第一篇稿件。** 到「内容 → 待审核」检查标题、正文、来源和配图。有了可用资料，也可以在这里点「生成图文」。满意后，如果想发布，到「运营平台」登录平台，确认发布权限，设置账号的每日发布时段，再对稿件点击「审核通过」，系统自动排期。

## 日常使用

| 你可能关心 | 在应用里怎么做 |
| --- | --- |
| 到了发布时间，需要开着电脑吗？ | 让 Mac 保持唤醒，桌面应用和后台保持运行，平台账号保持登录。遇到登录验证时，可以接管网页，处理后继续。 |
| 每篇都要自己审核吗？ | 新主题默认人工审核。你可以在「运营计划 → 日常操作 → 内容审核策略」中让之后生成的 AI 新稿通过自动检查后排期，或按评分分流。手写稿仍由你审核。 |
| 能控制 AI 费用吗？ | 模型、搜索和生图按你选择的服务计费。在「Token 用量 → 预算设置」可分别设置当前主题和全部主题共享的每日上限，以百万 Token 为单位，也可选不限。 |
| 草稿和经营数据存在哪里？ | 资料、草稿和执行记录主要保存在本机。调用外部服务时，相应输入会发给该服务。导入经营表格时，可以限定哪些汇总数据或脱敏字段允许 AI 读取。 |
| 团队能安排其他工作吗？ | 在「看板」分配任务、设置依赖、查看进度。每个看板默认手动管理，需要时可单独开启自动执行。 |

[日常操作与常见问题](docs/user-guide.md) · [手动写稿与草稿保存](docs/writing-editor.md) · [配图效果与配置](docs/visual-generation.md)

## 开发与许可

[本地运行与 macOS 打包](docs/desktop-development.md) · [Windows 开发与测试包](docs/windows-development.md) · [功能与运行参考](docs/operations-reference.md) · [代码地图](docs/code-map.md) · [贡献指南](CONTRIBUTING.md)

### 本地运行服务端和桌面端

<details>
<summary>展开 macOS 双终端启动命令</summary>

需要 macOS、Git 和 Xcode Command Line Tools。打开两个终端，均在仓库根目录执行，并使用相同的独立开发数据目录。

**终端一：启动服务端（Gateway）。每次启动或重启前，先执行停止命令，等待成功退出后再启动。**

```bash
export HERMES_HOME="$HOME/hermes-operations-dev"
export HERMES_RUNTIME_DIR="$HERMES_HOME/tools"
source ./activate
./.hermes/bin/hermes gateway stop
./.hermes/bin/hermes gateway run -v
```

**终端二：启动桌面端。保持终端一的服务端运行。**

```bash
export HERMES_HOME="$HOME/hermes-operations-dev"
export HERMES_RUNTIME_DIR="$HERMES_HOME/tools"
source ./activate
npm ci # 首次运行或依赖变化时执行
HERMES_DESKTOP_HERMES_ROOT="$PWD" npm run dev --workspace apps/desktop
```



**windows**

```bash
cd C:\Users\dm\code\operation-agent
$env:HERMES_HOME = "$env:LOCALAPPDATA\hermes-operations-dev"
$env:HERMES_RUNTIME_DIR = "$env:HERMES_HOME\tools"

& 'C:\Program Files\Git\bin\bash.exe' -lc 'source ./activate && hermes gateway stop && hermes gateway run -v'
```

```bash
cd C:\Users\dm\code\operation-agent
$env:HERMES_HOME = "$env:LOCALAPPDATA\hermes-operations-dev"
$env:HERMES_RUNTIME_DIR = "$env:HERMES_HOME\tools"
$env:HERMES_DESKTOP_HERMES_ROOT = (Get-Location).Path

& 'C:\Program Files\Git\bin\bash.exe' -lc 'source ./activate && unset ELECTRON_RUN_AS_NODE && npm run dev --workspace apps/desktop'
```


首次使用独立数据目录，需要在桌面端 **设置 → 模型** 中配置模型提供方；其他配置空间的凭证不会自动继承。更多环境、连接与调试说明见[本地开发指南](docs/desktop-development.md#本地开发)。

</details>

<a id="打包并分发-macos-应用"></a>

[查看打包与分发步骤](docs/desktop-development.md#打包并分发-macos-应用)

从项目根目录运行 `bash release.sh windows` 或 `bash release.sh macos` 可以构建指定平台。Windows x64 使用 Git Bash、Python 3.11+ x64 和 Inno Setup 6.3+ 生成 Setup.exe 与 MSIX。Apple Silicon 原生终端生成 arm64 DMG 与 ZIP。本地产物位于 `apps/desktop/release/`。

`bash release.sh` 或 `bash release.sh all` 会通过 GitHub Actions 构建 Windows x64 和 macOS arm64 两套安装包，等待完成并下载到 `apps/desktop/release/actions/<运行编号>/`。从其他环境指定目标平台也使用 Actions。首次使用时，将工作流合入默认分支，推送待打包的提交，并使用有 Actions 写权限的账号执行 `gh auth login`。两个入口都使用干净的 Git 提交，版本取自 `pyproject.toml`。这些命令生成测试分发包，正式发行所需的 Windows 签名和 macOS 公证需另行完成。

## 许可证

本项目基于 Nous Research 的 Hermes Agent 开发，遵循 [MIT 许可证](LICENSE)。第三方依赖与独立技能遵循各自的许可证。

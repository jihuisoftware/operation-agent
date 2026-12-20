# 营运智能体 v1.0 验收记录

2026-12-21 · 开发分支 `operation` · 最近一次配套构建 `13a94da0bf1c2f8a17ea7dc2efa845974bc84c64`

**当前不满足 v1.0 发行条件。** 本表用[交付设计的 T01–T20](04-delivery.md)核对现有实现。每行只说明已经取得的证据。真实平台写入、真实设备、外部试点和正式发行分别需要独立验收。现有公开下载仍是 v0.3.0。

## 验收矩阵

| 编号 | 可复核的结果 | 尚待验证或实现 |
| --- | --- | --- |
| T01 | [三方并发](../../tests/plugins/test_operations_phone_lessons.py)仅一方成功。[两台 Android 11 模拟器与本地网页练习板](../../evals/operations_platforms/android-lab/dual-board.mjs)分别验证网页与手机先领取。两轮各有一份许可、一份回执，Android 新增卡片分别为零张和一张。丢失存卡响应后重启原应用，重复核对不新增卡片。 | 两台真机与真实网页平台的提交互斥。练习板使用合成账号和素材，网页侧为本地接口请求，没有对外发布。 |
| T02 | [断线演练](../../evals/operations_platforms/write-attempts.mjs)两客户端发布、三客户端主动评论，各领取、许可、扣次一次。点击前后断线分别收到 0 和 1 次提交，没有自动重试。[发布](../../tests/plugins/test_operations_write_attempts.py)和[评论](../../tests/plugins/test_operations_comment_receipts.py)核对原尝试。评论最终回执丢失时，重开后可由已验证的步骤确认原评论。 | 合成页面与桌面协议，真实平台的结果查询与弱网下迟到时序待验。 |
| T03 | [素材跨通道核对](../../apps/desktop/electron/android-export.test.ts)忽略过期 USB 响应。练习板和主动评论旧回执不能释放新租约。[换客户端核对](../../evals/operations_platforms/write-attempts.mjs)只记录重新载入后才出现的同文候选，未确认成功或重发。 | 真机换线、切换业务和手机应用重启同时发生。 |
| T04 | [实际账号台账](../../tests/plugins/test_operations_principal_ledger.py)覆盖槽位切换、原账号恢复、额度、身份不明与旧客户端。[跨位置接管](../../tests/plugins/test_operations_phone_scope.py)核对同平台实际账号、旧租约排空、旧登录不能授权新任务、不同平台同编号隔离及多步骤通知中断。 | 多个真实账号、不同平台的稳定标识及并行隔离。 |
| T05 | [窗口绑定](../../apps/desktop/electron/android-usb-session.test.ts)、[远程路由](../../apps/desktop/electron/desktop-remote-route.test.ts)及[隔离窗口](../../evals/operations_platforms/android-ipc.mjs)验证归属和拒绝远程操作。 | 原生焦点、确认框与实机连接的组合。Electron 联测使用模拟焦点。 |
| T06 | [手机接管](../../tests/plugins/test_operations_phone_control.py)、[睡眠与重验](../../tests/plugins/test_operations_sleep.py)和[网页跨主题接管](../../tests/plugins/test_operations_web_handover.py)覆盖接管、窗口过期和迟到回执。[旧读取失效](../../tests/plugins/test_operations_phone_reads.py)验证私信、通知、采集与动作核对不能沿用旧请求，保留登录探测和在途提交回执。[通知交还联测](../../evals/operations_platforms/notification-handover.mjs)在手机与网页两条路径验证定时和直接重试均不能写入，离线 Chrome 只读确认手动回复。 | 真实睡眠、系统验证页、手机触摸、敏感应用和厂商差异。 |
| T07 | [共享收件](../../tests/plugins/test_operations_shared_inbox.py)覆盖相反到达顺序、并发、弱匹配、单次回复和主题隔离。[双机联测](#手机评论编号与撤回确认)核对同一通知下两部手机各自的回执、撤回和网页处理记录。 | 真实设备上的平台分享字段缺失及多账号误关联率。 |
| T08 | [素材撤回](../../tests/plugins/test_operations_asset_consent.py)、[搜索撤权](../../tests/plugins/test_operations_search_lessons.py)与[写入准入](../../tests/plugins/test_operations_write_attempts.py)覆盖许可前撤回与已提交事实保留。[提交前复核](../../tests/plugins/test_operations_submission_authority.py)覆盖新旧执行器中切回原账号、网页交还、旧许可重放与断线后回执。 | 跨端切换、撤销与平台实际提交之间的竞态。不能撤回已发生的外部动作。 |
| T09 | [原图传输](../../apps/desktop/electron/android-export.test.ts)和[本地文件演练](../../evals/operations_platforms/android-files.mjs)验证摘要、碰撞、中断、文件已变化及局部清理。[授权复核](../../tests/plugins/test_operations_phone_export.py)覆盖账号、主题、接管和共享素材撤回。[Android 11 模拟器](../../evals/operations_platforms/android-lab/README.md#素材传输与换线)在确认期间切换账号或主题再切回，均未开始写入。 | 真机相册、系统授权、存储空间不足与不同文件系统。 |
| T10 | [受限读取器](../../apps/desktop/src/plugins/operations/search-lesson-reader.test.ts)与[浏览器演练](../../evals/operations_platforms/search.mjs)在六个合成站点、四种布局检查入口、敏感页、语言路径、改版和 POST 冻结。核对许可期间即使网址未变，也会在访问前复查表单及页面风险。明确标记的推广卡片、透明链接和隐藏的空状态不作有效证据。[规则回退](../../tests/plugins/test_operations_search_lessons.py)覆盖结果区变化、跨语言改版、重音等价和重新验证。[公开正文](../../evals/operations_platforms/article.mjs)核验同号不同语言的识别与隔离。 | 更多真实平台、恶意页面以及需要登录的流程。 |
| T11 | [字段检查](../../apps/desktop/src/plugins/operations/search-discovery.test.ts)与[离线 Chrome](../../evals/operations_platforms/search.mjs)发现伪装成搜索的验证码框时没有读取输入值。多语言敏感正文不离开嵌入页，[桌面复核](../../apps/desktop/src/plugins/operations/article-reader.test.ts)未调用截图。[隔离接口测试](../../tests/plugins/test_operations_lesson_privacy.py)用合成标记检查主题、目录、日志、业务备份与动作诊断，并阻止模型调用。[手机教学](../../tests/plugins/test_operations_phone_lessons.py)拒绝原始字段。 | 更多语言、无标签敏感内容、真实设备及系统日志和缓存仍待验。 |
| T12 | [版本回退](../../tests/plugins/test_operations_search_lessons.py)验证漂移冻结、恢复后重新试跑和许可失效。 | 已有写入流程改版后的完整恢复，不得以旧版只读许可升级为写权限。 |
| T13 | [交叉演练](../../evals/operations_platforms/worker-versions.mjs)在四组新旧执行组件和后端上验证登录与采集。旧组件连接新后端另跑两组通知回复，确认正常只提交一次、接管后零发送和零重复调度。另见[命令协议](../../tests/plugins/test_operations_execution_contract.py)和[网页读取](../../apps/desktop/src/plugins/operations/read-search.test.ts)。 | 两个完整安装包的原生宿主跨版本写入和真实系统授权。v0.3.0 的多步骤通知只能按剩余次数复核。 |
| T14 | [预算进程中断](../../evals/operations_platforms/budget-recovery.py)验证 3 个中断进程、迟到证据及 3 次重放。最后 4 次扣费，已知 42 Token，2 项不完整，1 项有价格。 | 服务商真实账单、实际模型缓存及等质量成本对照。 |
| T15 | [迁移与回退](../../evals/operations_platforms/portable-rollback.py)在首个库落盘后中断，恢复时保留 1 项未决且没有可执行命令。旧插件拒绝受保护的迁移目录。[双包窗口回读](../../evals/operations_platforms/README.md#两个轻量包交替启动)在同一临时配置中交替启动两个版本的 Electron 主窗口与包内后台，验证升级、回退、重新升级。[旧稿来源修复](../../evals/operations_platforms/upgrade_draft.py)保存一次，保留正文与有效来源，未产生交审和排期。[通知回退](../../evals/operations_platforms/upgrade_handover.py)验证交还手机后 v0.3.0 不会重新派发、开放旧重试或许可旧队列提交。 | 覆盖安装、系统重启、正式发行包及系统级回滚。回退前先交还手机。 |
| T16 | [固定会话](../../tests/plugins/test_operations_session_authority.py)验证模型切换不重写原前缀，撤权、关闭和登录切回后旧调用失效。 | 真实服务商缓存命中和计费。 |
| T17 | [账号轮询矩阵](../../evals/operations_platforms/poll-results.json)覆盖 1、4、8 主题及 1、2、3 客户端。[轻量包 HTTP 验证](../../evals/operations_platforms/README.md#轻量包内的-http-轮询)中，三客户端轮询八主题，1,120 轮负载下其余七个主题各完成 70 条命令，最长等待八轮。 | 三台物理终端、跨主机网络、后台任务同时运行及长时间写锁争用。 |
| T18 | [改排边界](../../tests/plugins/test_operations_plan_limits.py)验证停运跳过、账号与技能缺口、过期结果作废、学习问题与改排一起回滚。搜索试跑的新反馈在生成期间到达时，过时的改排也不会写入。 | 实际业务中的建议有效性与纠正次数。 |
| T19 | [跨端读数](../../tests/plugins/test_operations_metric_samples.py)按身份、口径、窗口和采样时刻去重，同刻冲突排除出均值。[网页采样](../../tests/plugins/test_operations_publication_metrics.py)与[手机分享](../../tests/plugins/test_operations_phone_metrics.py)分别保存。[离线 Chrome 与 Android 11 联测](../../evals/operations_platforms/android-lab/metrics.mjs)同一作品网页 27 条评论、手机文本 31 条，分别保留。缺失、精确零值、重复接收、撤回、失焦和时钟偏差有独立检查。 | 使用合成页面和文本，手机端核对了系统分享，来源未经平台认证。实际平台布局、受限链接、第三方原生 App 自动采样、真实设备时钟与口径仍待验。 |
| T20 | [解绑与重连](../../apps/desktop/electron/android-wifi.test.ts)覆盖失效扫描、续租、清理摘要、配置隔离以及保留待核对传输和接管。 | 真机撤销系统调试授权、应用重装、旧系统备份恢复及跨电脑验证。 |

## 公开正文教学验收

网站入口另做[接口与旧配置测试](../../tests/plugins/test_operations_manual_platforms.py)及[跨版本窗口组件演练](../../evals/operations_platforms/worker-versions.mjs)。当前后端拒绝含常见凭据的新增链接，旧版后端返回的合成令牌也未进入新版目录缓存或网页请求。修复只接受同一站点的首页，保留已验证的规则，阻止修复前的导航许可和正文预览继续使用。计划仅向模型提供待核对的入口数量。覆盖合成样本，未覆盖所有网站的自定义链接格式。

T10–T12 已延伸到手动打开的公开详情页。[`9441363579` 测试包](#分区搜索与正文教学)包含分区搜索与正文教学。上一份 `cfcb77a33f` 测试包和 `04937d21fd` 连续运行快照不含这两项功能。

- [Chrome 演练](../../evals/operations_platforms/article.mjs)验证三种版式与两种路径的六组组合。每组执行搜索、一次结构示范、两篇独立试跑、第四篇预览与确认入库。正文检查自身没有新增站点请求。敏感内容未返回预览，版式变化冻结正文。
- [分区正文](../../apps/desktop/src/plugins/operations/article-reader.ts)要求主区域内只有一篇文章，页头内有唯一标题，正文是单独标记为 `articleBody` 的区块。标题或正文区重复、段落跨区时不取正文。原版式的读取许可不能沿用。新规则启用后使用正文协议 2，仅支持协议 1 的旧窗口不会显示这条规则的读取入口。回退后仍需重新试跑。
- [窗口测试](../../apps/desktop/src/plugins/operations/article-reader.test.ts)验证演示和试跑不取正文，切页、敏感表单和取消会中断。[后端测试](../../tests/plugins/test_operations_article_lessons.py)验证来源归属、确认后入库、摘要不匹配、规则撤销、额度和版本回退。当前只处理选定路径及纯文字文章，真实站点与更多敏感场景待验。

### 搜索结果区、推荐内容与手机分享

开发分支使用[网页读取器](../../apps/desktop/src/plugins/operations/search-lesson-reader.ts)识别唯一的搜索结果区。本次在[六个离线站点](../../evals/operations_platforms/search.mjs)上运行真实 Chrome，三个分区站点都把同类推荐内容放在结果区外。推荐内容前后移动不影响试跑，结果区显式为空时也不会取区外编号。分区变成普通页面后，助手在提取编号前停止，重新示范和验证后才可继续。后台接受固定的布局名，不保存区域标题、选择器或网页脚本。

[正文演练](../../evals/operations_platforms/article.mjs)核对区外文章没有进入最近结果，也无法直接取得后台的正文示范许可。使用两个隔离的 Android 11 模拟器、收件 0.4 和日语路径，按[双机步骤](../../evals/operations_platforms/android-lab/README.md#同一窗口连接两台模拟器)运行普通分享和争用最后一个名额两轮。核对同址关联、分别编号、单条撤回和另一台重放。第二轮预置 99 条，丢失一次回执后核对原编号，清理后下一份为 101。USB 枚举和确认由测试程序提供，未使用真实设备。

[四进程回读](../../evals/operations_platforms/upgrade_articles.py)在源码模式新增 `--region-articles`。用 v0.3.0 回读正文后重新升级，搜索结果范围、分区正文协议、手机关联、一次扣费和网页观察记录均保留。旧版不执行新规则。已在打包版进程中复核。较早的开发版不认识两个新增布局名，回退到这些开发版时技能目录可能无法显示。

结果区识别目前只接受固定的中、英、日、韩文区域标签。一个主区域内最多检查 16 个带标签的候选区域，目标区超过 256 个候选链接时停止，最多查看前 50 个链接并返回 5 个不同的公开作品编号。新版本支持直接标记和引用当前区域内唯一可见的纯文字标题。引用失效、标题重复或引用区外节点时停止。

[推广标记检查](../../apps/desktop/src/plugins/operations/lesson-placement.ts)在读取链接前排除显式标记的广告、赞助或推荐卡片，含同一卡片上未单独标记的其他链接。六站各换词一次，只改变推广链接，后台均拒绝将其算作第二次成功。六组正文演练另检查推广编号不能取得示范许可，详情页临时标出推广时不生成预览。未标记的推荐仍可能混入，未知标记和真实网站待验证。标题引用与推广识别为 `9441363579` 构建后的新增能力。

### 试跑反馈与今日安排

六个合成站点均完成四次试跑。首次成功后，第二次只换推广链接，第三次网页明确显示没有结果，进度仍为 1/2。第四次获得不同作品后通过。改版后从[历史版本](../../evals/operations_platforms/search.mjs)读回四次试跑、两次成功、两次失败。失败中重复和无结果各计一次。验证后另有一次成功的空搜索。

[接口回归](../../tests/plugins/test_operations_search_lessons.py)确认颠倒编号顺序仍算重复，迟到回执、取消清理和伪造原因不能重复记数。[今日安排](../../tests/plugins/test_operations_plan_limits.py)只显示按主题汇总的原因及换词建议，重复相同原因不会刷新计划，成功后提示消失。改排生成期间出现新的试跑问题时，原计划保留。旧版没有原因的失败仍只计入失败总数。以上为源码与离线 Chrome 的结果，未在 `9441363579` 包中提供。

## 三个客户端与八个主题的轮询

### 周期复查的连接开销

在 `c15c01478d` 上强制八个空闲主题的提示全部过期，逐次跟踪 SQLite 打开操作。单次账号轮询共打开 66 次连接，其中 2 次属于账号，8 个主题各需 8 次。原先每个主题分别为业务停用处理、登录同步、素材和规则同步、用量台账初始化及预算恢复查询打开连接。现在这些阶段在同一次主题初始化内复用连接，仍独立提交。主题归属解析、表结构与触发器初始化、最终心跳和领取流程保持分开。

[强制复查测试](../../tests/plugins/test_operations_poll_fairness.py)核对所有主题的旧版心跳，八主题的账号轮询从 66 次降至 34 次。分别强制过期 40 次，本机中位耗时从 99.60 降至 54.89 毫秒。[中断测试](../../tests/plugins/test_operations_storage_concurrency.py)在后续同步失败后用独立连接验证原业务的停用和排期取消已提交。以上测量直接进入账号轮询函数，未计入 HTTP 路由。未延长旧写入的发现间隔。

[上次轻量包](../../evals/operations_platforms/poll-http-after.jsonl)与[复用连接后的轻量包](../../evals/operations_platforms/poll-http-sweep.jsonl)各测 22 组，均使用本机回环 HTTP。每包 8,400 次计时轮询和 2,128 条回执，数据库连接总数从 136,651 降到 94,932，减少 30.5%。下表为三个客户端、八个主题的结果，耗时单位为毫秒。

| 场景 | 构建 | 平均连接数／轮询 | 轮询 P95 | 排队 P95 | 回执 P95 | 开始写事务 P95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 两秒空闲，首轮 | `296e82f61e` | 11.05 | 159.26 | — | — | 12.13 |
| 两秒空闲，首轮 | `cfcb77a33f` | 7.52 | 105.30 | — | — | 12.12 |
| 两秒空闲，复测 | `296e82f61e` | 11.05 | 137.65 | — | — | 12.11 |
| 两秒空闲，复测 | `cfcb77a33f` | 7.52 | 97.99 | — | — | 12.11 |
| 持续积压 1,120 轮 | `296e82f61e` | 18.38 | 143.14 | 1,208.91 | 16.13 | 16.61 |
| 持续积压 1,120 轮 | `cfcb77a33f` | 12.39 | 85.78 | 738.45 | 11.75 | 21.18 |

定时复测均有 299 次普通请求各打开 4 次连接，另 37 次复查从每次 68 降到 36，组内中位耗时从 137.11 降到 91.29 毫秒。持续积压时，每次回执从 11 降至 7 次连接。热门主题完成 630 条，其余七个主题各 70 条，最长等八轮。轮询开始写事务的 P95 有所上升，连续空闲时也有个别组合变慢。两份记录分时采集，不能据此推断其他机器或长时间写锁争用的表现。

[混合版本单次演练](../../evals/operations_platforms/README.md#周期复查与旧版写入)先等原版 `1992246c0c` 进程就绪，再让三个新版客户端预热。旧版入队未触发提示，新版在另一主题入队并于首轮领取。旧版任务于第 4 轮领取，等待 6.185 秒。两条回执均落在对应主题及窗口，没有重复派发、外部动作或写入许可。

### 首次减少请求中的目录连接

2026 年 12 月 20 日至 21 日复测。两份本地轻量包分别运行[九组 HTTP 对照](../../evals/operations_platforms/README.md#比较两个构建)。每个规模先连续空闲 112 轮，再加载 112 轮。每次空闲轮询打开的 SQLite 连接均从 7 次降到 4 次。九组负载下，每次轮询平均少打开 3 次，回执从 13 次降到 11 次。九组轮询 P95 均下降，但单主题、单客户端的排队 P95 略升，从 26.46 到 26.59 毫秒。

另用同一套脚本在八个主题、三个客户端下持续积压 1,120 轮。热门主题完成 630 条命令，其余七个主题各完成 70 条，最长等待八轮。每版核对 1,120 个命令的归属、状态和回执，无外部动作或写入授权。下表耗时按毫秒计算。两次测试依次运行，单次延迟差异受机器负载影响。

| 观测项 | 优化前 `3c5f29ed8c` | 优化后 `296e82f61e` |
| --- | ---: | ---: |
| 轮询阶段 SQLite 打开次数 | 71,820 | 61,740 |
| 轮询 P95 | 149.46 | 143.14 |
| 回执 P95 | 17.53 | 16.13 |
| 排队 P95 | 1,262.53 | 1,208.91 |
| 轮询内写事务开始耗时 P95 | 16.60 | 16.61 |
| 进程 CPU 时间（秒） | 265.99 | 251.27 |
| 逐轮采样内存峰值（MiB） | 187.59 | 187.55 |

在本次负载下，轮询打开数据库的次数减少约 14%，回执 P95 降低约 8%。写事务开始耗时和内存峰值相近。原始数据见[优化前](../../evals/operations_platforms/poll-http-before.jsonl)与[优化后](../../evals/operations_platforms/poll-http-after.jsonl)。

#### 两秒间隔空闲测试

两轮均在三个客户端、八个主题下各采集 336 次轮询。首次先测新版，复测先测旧版。两次的 SQLite 连接次数均从 4,720 降至 3,712，平均每次请求从 14.05 降至 11.05。进程 CPU 时间分别下降约 24% 和 20%。两轮的 P95 变化方向不同，目前无法断定尾部延迟下降。

| 两秒间隔 | 旧版 P50 / P95（毫秒） | 新版 P50 / P95（毫秒） | 旧版 / 新版 CPU 时间（秒） |
| --- | ---: | ---: | ---: |
| 首次 | 51.84 / 143.45 | 38.77 / 159.26 | 12.89 / 9.78 |
| 复测 | 53.20 / 146.08 | 40.57 / 137.65 | 13.15 / 10.53 |

复测按单次请求的连接次数分组。两版均有 299 次较轻的请求，中位耗时从 52.35 降到 39.33 毫秒。另有 37 次请求各多打开 64 次连接，中位耗时从 145.11 降到 137.11 毫秒。新版这一组最慢 193.05 毫秒，高于旧版 154.61 毫秒。后续排查见上方「周期复查的连接开销」。

两份构建各完成 8,400 次计时轮询和 2,128 次回执。按此次场景组合，数据库打开次数合计从 166,107 降至 136,651，约减少 17.7%。统计包含轮询和回执接口，不含启动预热和造数。未验证真实跨机网络及 168 小时持续负载。

### 优化前的首轮测量及定位

[私有接口回归](../../tests/plugins/test_operations_worker_http.py)在两个主题预热后对照同一账号的空闲轮询。原 HTTP 路径打开目录与运行状态数据库共 7 次，直接执行一次完整业务目录检查和轮询共 4 次。开发版让同一请求的路由和处理函数共用已检查的目录对象，账号存在性在轮询事务中检查。SQLite 连接不跨线程共享，下一次请求仍重新解析配置。测试覆盖更换配置、错误主题回执、账号不存在和迁移状态不完整。

T17 的[打包版 HTTP 实测](../../evals/operations_platforms/poll-http-results.json)使用本机 `3c5f29ed8c` 的应用代码、解释器与依赖。三组共 4,032 次轮询，另含 1,120 次回执。轮询与回执均拒绝无令牌请求。持续积压时，队列等待 P95 为 1.26 秒，七个低频主题没有遗漏一批任务。两秒节奏下的空闲轮询平均打开 14.05 次 SQLite 连接，包含接口鉴权、作用域解析与周期复查路径。没有启动应用后台定时任务，测量限于同一台电脑和同一账号。口径见[复现步骤](../../evals/operations_platforms/README.md#轻量包内的-http-轮询)。

## 手机评论编号与撤回确认

开发分支在 `9441363579` 测试包之后加入[评论编号](../../plugins/operations/comment_labels.py)。旧界面按设备摘要前八位显示来源。两台手机的前缀相同，用户就无法据此区别。现在按主题、账号槽位和实际收件账号编号。网页通知与两部手机共享一条消息，手机线索保留独立编号。编号不能作为回复许可。

- [双机联测](../../evals/operations_platforms/android-lab/README.md#评论和计数的登记响应中断)使用两台 Android 11 模拟器和收件 0.4。四份手机评论登记各丢弃一次响应，分别查询一次，编号与原回执全部相同。撤回前切换主题再切回，旧确认被拒，刷新后只撤回一条。两条完整网页通知各在合成页面确认一次回复。缺评论编号的一条仅供人工核对。
- [升级演练](../../evals/operations_platforms/comment-upgrade.py)使用编号前的 `4a1e0842b8` 真实插件写入。历史记录补号后，旧插件可以继续增删。撤回线索 3 后新建线索 4，原来两条及其回执保持不变。另用原版 v0.3.0 验证旧接口拒绝和重新升级后的状态。
- [回归](../../tests/plugins/test_operations_shared_inbox.py)覆盖登录退出再恢复、主题切换、相同设备摘要前缀、并发重放和撤回。撤回移除该条关联及显示编号，保留事件防重摘要和账号范围内的递增计数。彻底删除主题后计数清除。旧桌面只发送线索 ID，仍按当前账号和主题限制删除，缺少新版的撤回确认复核。

USB 枚举、确认弹窗和网页通知为本地测试输入，未验证真机、真实账号和第三方平台提交。

## 教学、分享与回收站

[删除与恢复回归](../../tests/plugins/test_operations_recycle_lessons.py)验证软删除后仍可核对原试跑或取消尚未授权的领取。恢复后不再接受删除前打开的网页或手机确认。主题彻底删除和模拟 31 天后业务到期时，会清除对应的教学、规则历史、文章索引和手机来源，保留防重记录。其他主题的教学仍可读取。移除网站和解除无线绑定的确认框另行说明不可恢复的影响。

[回退期间清理](../../evals/operations_platforms/upgrade_teaching.py)在 v0.3.0 原始插件及新版回读时均未发现残留的网页教学或手机关联。另用 `03ed71a499` 插件在临时业务库复现永久删除后的残留，升级后与再次打开时均确认清理完成，原文章事件和练习卡防重记录仍在。验证覆盖本机数据库逻辑删除，不涉及用户备份、外部账号或设备文件。

## 练习卡领取中断与取消

T01–T03 增加[取消与发放许可并发](../../tests/plugins/test_operations_phone_lessons.py)及[跨版本恢复](../../evals/operations_platforms/upgrade_lesson.py)。仅当原设备的未发许可记录与执行尝试一致，且不存在许可、回执及在途提交时，才可以显式取消。旧记录缺少证据时保持待核对。取消后不能再使用原样例编号，其他设备已经打开的确认也会失效。

[两台 Android 11 模拟器与本地网页练习板](../../evals/operations_platforms/android-lab/README.md#练习板回执)实测许可发放后中断，只保留核对入口。另一次丢弃领取响应，重新连接原手机后确认取消，未发放许可、未存卡。用户重新选择素材并确认后取得一份许可、一张卡和一份回执。双机加网页争用另跑两轮，网页先领取时手机保存零次，手机先领取时只保存一次。确认由测试脚本提供，使用离线教学场，未验证真实平台。

## 手机分享与教学的跨窗口确认

T05、T07、T08 新增[手机操作的确认范围](../../plugins/operations/phone_review.py)。主题切走再返回，旧确认不能登记评论、计数或文章，先前已关联的原文与回执仍可用。教学场存卡时，领取记录和最终许可须属于同一次确认。授权后切换主题可以重新核对原回执，不会生成第二份许可。见[教学与回执测试](../../tests/plugins/test_operations_phone_lessons.py)。

[Android 11 模拟器联测](../../evals/operations_platforms/android-lab/README.md#确认期间切换主题)使用私有接口模拟另一窗口切走后返回。试跑预约后切换时没有调用手机试跑，也没有存卡或写入许可。评论登记确认期间切换时，旧请求与只读查询都被拒绝，零分享、零回复。新确认后，三条评论、两份计数及文章最后名额的丢包核对通过。另测网页和两台模拟器竞争同卡，手机先领取和网页先领取各一轮，每轮仅有一份许可和一份回执。枚举、确认框及网页侧操作使用本机夹具。早期本地包 `a77f453456` 不含本轮保护。

## 手机原图导出的授权与换线

[桌面窗口测试](../../apps/desktop/src/plugins/operations/accounts.test.tsx)核对收到登录身份变化后断开原连接、移除截图。账号、授权版本和业务暂停状态变化后，素材库会关闭已打开的手机记录。主进程在最终素材核对后再核验前台和设备身份。写入后的授权发生变化时保留待核对登记，旧副本核对期间发生变化时不覆盖上次结果。

开发分支在 `a77f453456` 构建之后新增导出前的授权核对。桌面只向当前配置、业务和选中主题请求一张素材的授权信息。账号重新绑定、登录身份变化、切换主题、人工接管、素材撤回或恢复会使之前的确认失效。旧后端缺少核对信息时，新桌面拒绝导出。原有待核对传输仍可在同一设备只读核对。

本地临时目录和 Android 11 模拟器均运行[换线演练](../../evals/operations_platforms/android-lab/transfer.mjs)。两次确认分别切换账号绑定与主题后再恢复，每次均为零写入、零文件核对、零待核对任务。之后重新确认，写入一次并丢弃响应。重新连接后核对原文件和复用检查各一次，撤回后拒绝再次导出。ADB 实际写入模拟器，设备枚举、用户确认、断线和 USB 与 Wi-Fi 切换使用夹具。仍需真机验证。手机文件系统和本地数据库没有共同事务，已经开始写入的文件不能保证撤回。

## 手机网址与网页来源的协同验收

[评论和计数的丢包验证](../../evals/operations_platforms/android-lab/README.md#评论和计数的登记响应中断)使用两台隔离 Android 11 模拟器、收件 0.4 测试 APK 和本地测试接口。三条评论线索和两份计数各丢弃一次成功响应，各只读查询一次，均找回本次状态，无重复登记。缺少原生评论编号时转人工。两条完整评论在模拟审批前没有命令，审批后分别在本地 DOM 产生一次回复。网页 27 和手机 31、19 仍分别保留。另跑正常响应和双机文章最后名额回归。没有操作真实账号。

[v0.3.0 回退](../../evals/operations_platforms/upgrade_inbox.py)验证旧路由拒绝三类手机准备及回执查询。重开新版后一条关联、一条撤回，只有一份网页原通知，未创建回复任务。计数满额与响应丢失有[独立测试](../../tests/plugins/test_operations_phone_metrics.py)。旧版本分别使用仓库归档和从原始提交重建的 ZIP 包内环境，新版使用开发分支和下方 `a77f453456` 包内环境。

[最后一个名额的双模拟器演练](../../evals/operations_platforms/android-lab/README.md#两台手机共用最后一个名额)在同一窗口通过两轮，中间另跑一轮普通双机分享。预置 99 条合成线索，两台 Android 11 模拟器同时分享一篇已在离线 Chrome 核对的原文。两个线程竞争私有接口，只有一个取得第 100 号。丢弃其成功响应后，桌面通过一次只读查询找回原编号，另一台收到已满提示。确认清理一条过期记录后，另一台登记为第 101 号。撤回一台并断开后，另一台可继续核对，保留 98 条待匹配和 1 条已关联记录。使用测试 APK，USB 枚举、用户确认、已有数据、过期时刻和丢包均由夹具提供。

[源码升级与回退](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)增加 `--article-capacity`。旧插件回读期间记录总数、撤回状态、已清空字段和序号均保持，重新升级后原编号和防重仍生效。另在下方双包窗口演练中核对清理与回执。真机传输、真实平台及系统覆盖安装待验。

开发分支的[写稿引用联测](../../tests/plugins/test_operations_writing_sources.py)用合成手机分享和经过两轮验证的正文规则关联一份网页资料。撤回手机线索后草稿可以继续使用原文，删除原文则阻止交审。恢复原文不会恢复已撤回的手机线索。另用已排期稿件核对删除受阻，取消后才允许删除，恢复资料后仍未重新排期。[编辑器窗口演练](../../apps/desktop/e2e/writing-native.mjs)另用模拟接口检查离线恢复后只保留有效引用。上述检查不涉及真实平台发布。

在 `7a2b79d384` 构建之后，开发分支增加了[手机文章线索清理与满额测试](../../tests/plugins/test_operations_phone_articles.py)。使用隔离主题登记 100 条线索后，原事件仍可取回编号，新事件返回已满。确认清理一条过期线索后，新事件取得第 101 号。确认期间若过期名单被同样数量的其他线索替换，清理会被拒绝。[桌面测试](../../apps/desktop/electron/android-reference.test.ts)区分已满和收件结果未知。此项使用模拟手机输入。

在[双模拟器文章联测](../../evals/operations_platforms/android-lab/README.md#同一窗口连接两台模拟器)中，两个不同启动身份同时向同一窗口分享同一篇日语目录下的合成文章。两台各自收到可在列表核对的编号，重放后仍为两份线索、一条原文。按第一台的回执撤回并断开后，第二台可继续核对，编号不变。用户确认和设备枚举为测试输入。[后端回归](../../tests/plugins/test_operations_phone_articles.py)另验旧库升级、登录切换、回收、撤回和删除正文规则后重新示范，不能恢复旧分享事件。以下 `a1f97b9bb3` 安装包早于编号功能。

第 4 版在 Android 11 ATD 模拟器和离线 Chrome 实测普通文章、带语言目录的文章及两种正文布局。每组均用一篇示范、两篇独立试跑和第四篇确认入库。电脑仅登记用户确认的完整路径类型和网址摘要，手机先分享与网页先保存都只关联一次。网页同时出现 `/ja/post/public` 和 `/ko/post/public` 时，后者不能使用前者的正文许可，尚未提取文字就被拒绝。手机分享同号韩语地址时也不能登记到日语规则。带查询参数或 `/dm/` 前缀的地址不开放共享。

[收件应用联测](../../apps/android-share/README.md#离线联测)另核对第 4 版评论线索先后两种顺序、缺编号时转人工、网页 27 条与手机 31 条各自保留、失焦关闭及撤回。平台、评论动作和确认框均为本机测试输入，使用真实 Activity、内容提供程序、应用校验、桌面设备会话及私有接口。旧桌面测试包 `ad5508d77f` 未包含第 4 版的支持。

第 2 版「营运收件」在 Android 11 AOSP ATD arm64 专用模拟器上与 Chrome、实际桌面设备会话及隔离私有路由完成[双向顺序联测](../../evals/operations_platforms/android-lab/article.mjs)。同一分享事件重复接收只保留一条，同一网址只关联本机明确确认过的资料。手机先分享时，未入库前保持等待。网址带查询参数时不能共享。演练使用合成 USB 枚举、人工确认和站点，APK 摘要、前台窗口、系统分享、内容提供程序及 SQLite 记录均实际核对。评论线索的两种顺序和弱匹配回归也通过。完整运营及验收 157 文件 1,276 项，桌面相关 110 文件 978 项。

已验证的只是公开网址关联，不能推断手机看到的正文版本、第三方应用登录身份或真实提交结果。多部实体手机、不同厂商系统、USB 与无线网络切换及真实平台仍待验。下方 `66642a3264` 安装包不包含这次新增的文章入口。

## 本机打包与升级

### 评论线索编号与试跑反馈

从干净克隆 `13a94da0bf` 构建 Apple Silicon 轻量测试包，版本号仍显示 0.3.0，临时签名，未经 Apple 公证。Android 两份测试 APK 沿用上批。进入本机 `apps/desktop/release/validation-13a94da0bf/` 运行 `shasum -a 256 -c SHA256SUMS` 可复核。没有覆盖安装或更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-13a94da0bf-local-arm64.dmg | 473156205 | `8204df9914ddc2b5ff4e09c716c488dc96dbb97763908fb92c128b09757ac31b` |
| Operations-Agent-0.3.0-13a94da0bf-local-arm64.zip | 479687250 | `019aed065a5771deaa5d9038ce0ada7a94eb76336aa214f75ea58933ae938caa` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

- 镜像校验通过。构建目录和解压副本通过严格签名检查。源码、构建目录、ZIP 副本分别执行[四进程回读](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)，均通过默认和 15 个附加场景。
- 与原版 `1992246c0c` 交替打开两份应用，四次均在临时配置启动各自的后台并载入原工作计划。用新版包内接口模拟四次试跑，回退再升级后，在真实窗口核对两次成功、一次无结果、一次结果重复。停用后重新打开目录，独立进程确认停用与进度仍保留。
- 与尚无评论编号的 `9441363579` 另做[编号迁移](../../evals/operations_platforms/README.md#手机评论线索的编号迁移)。旧包撤回线索 3 后新增线索 4。在新包的消息详情看到网页和两条手机来源。窗口中取消撤回 1，确认撤回 2，详情只剩网页和手机 1。退出后用新包独立读回，线索 1、4 保留，线索 2 的原回执显示已撤回。没有创建动作或命令。手机线索为合成输入。

### 分区搜索与正文教学

用干净克隆 `9441363579` 构建 Apple Silicon 轻量测试包。版本号仍为 0.3.0，临时签名，未经 Apple 公证。本机目录 `apps/desktop/release/validation-9441363579/` 中的 Android 测试 APK 与上批一致。进入该目录运行 `shasum -a 256 -c SHA256SUMS` 可复核，未更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-9441363579-local-arm64.dmg | 472978541 | `56f28201f8f6c736ccd8a017e4b55ec257a009def423952bc36aff977f7cffca` |
| Operations-Agent-0.3.0-9441363579-local-arm64.zip | 479695705 | `233c896cc8c94143dc66ec506aa38da1a9092693cb6b64f8f7bc0e5e243c14e9` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

镜像校验通过。构建目录及 ZIP 解压副本分别通过严格签名检查和四进程升级演练，包含默认和 14 个附加场景。修复演练入口后，通过包内插件登记搜索与正文规则。回到新版时检查搜索结果范围、两次验证记录、同址手机分享和扣费次数。

另用原版 `1992246c0c` 与本包执行[双包窗口演练](../../evals/operations_platforms/README.md#两个轻量包交替启动)，四次启动真实 Electron 窗口和各自的后台。再次升级后，在「搜索技能」核对原入口、`/ja/find`、结果区列表和正文逐次确认状态。在窗口中停用技能，关闭并重新打开目录，正文仍随搜索暂停。退出后独立进程确认停用落盘，两项验证进度仍各为 2。合成教学由包内插件登记，未在该窗口访问真实网站。退出后两份应用的签名与表内四份文件的摘要复查通过。

### 主题初始化与周期复查

从干净克隆 `cfcb77a33f` 构建，测试包在 `apps/desktop/release/validation-cfcb77a33f/`。进入该目录运行 `shasum -a 256 -c SHA256SUMS` 可复核。Apple Silicon 轻量包仍显示 0.3.0，临时签名，未经 Apple 公证。Android 两份测试 APK 沿用已验证的版本。公开下载保持不变。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-cfcb77a33f-local-arm64.dmg | 473195908 | `32f61d68248ce48646498c84f9f735c237b661ec72d0e1b20d9441091f80b87f` |
| Operations-Agent-0.3.0-cfcb77a33f-local-arm64.zip | 479678278 | `000a8947da14b0438158f04c86e4c9e142e532ae578310b6af2e855704f2cb5f` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

镜像验证通过。构建目录和解压副本均通过严格签名检查、四进程回读和 13 个附加场景。再用同一份临时配置依次打开原版 `1992246c0c`、本版、原版和本版，四次都启动了包内后台并在真实窗口载入原主题和工作计划。核对了旧入口修复、草稿及有效引用、未完成教学的取消删除与恢复。另一个合成主题由旧版彻底删除，返回新版后没有教学和手机关联残留，重复提交保护仍生效。

### 轮询与回执优化

本机目录 `apps/desktop/release/validation-296e82f61e/` 来自干净克隆，打包提交为 `296e82f61e`。Apple Silicon 轻量预览版沿用 0.3.0 版本号，临时签名，未经 Apple 公证。两份 Android 测试 APK 与上一批相同。可在该目录运行 `shasum -a 256 -c SHA256SUMS`。没有覆盖系统安装或更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-296e82f61e-local-arm64.dmg | 473065005 | `84de35b11d9cc2b572a924419eeead5a4dd2bb5a955d04690a3eba6f2a91264e` |
| Operations-Agent-0.3.0-296e82f61e-local-arm64.zip | 479679519 | `1bec25fb8bbb5bdbf6bd50ec1351d7ab0a476f436ea49f15b92c714e07f1f9a0` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

DMG 镜像、应用清单及严格签名校验通过。构建应用与 ZIP 副本均完成默认场景和 13 个附加场景。[两个包的交替验证](../../evals/operations_platforms/README.md#两个轻量包交替启动)使用原提交 `1992246c0c` 重建的旧版。四轮真实主窗口和网关均正常启动，保留原有业务、主题和回执归属。再次升级时在窗口中完整核对待处理的教学试跑、取消删除、移入回收站和恢复。恢复的主题保持暂停，没有派发新任务。

### 手机操作确认和教学清理

在独立干净克隆中构建 `3c5f29ed8c`，包含手机原图导出复核、主题切换保护、未授权领取取消和教学清理。本机验证目录为 `apps/desktop/release/validation-3c5f29ed8c/`。Mac 轻量版适用于 Apple Silicon，显示 0.3.0，仅临时签名，未经 Apple 公证。两份 Android 测试 APK 沿用已验证的版本。公开下载未变。进入该目录运行 `shasum -a 256 -c SHA256SUMS` 可复核。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-3c5f29ed8c-local-arm64.dmg | 473018324 | `847ac04fc592a01f82efd7fbd1c74262f7b292f2bbf0b661a2acbc12b6391ccd` |
| Operations-Agent-0.3.0-3c5f29ed8c-local-arm64.zip | 479674786 | `85d480956f396aa64f01f6708511ab8f7faa36f13254ae06b938ab1f1d21d316` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

镜像校验通过。构建应用与 ZIP 解压副本通过清单、严格签名及四进程回读。工作区、构建目录和解压副本均验证默认及 13 个附加场景。旧版从原始提交 `1992246c0c` 本地重建，未比对线上安装文件。

[两个轻量包交替启动](../../evals/operations_platforms/README.md#两个轻量包交替启动)在同一临时配置中打开四次真实窗口和包内网关。首次升级后，夹具使用私有教学接口在同一业务的另一个主题中预约一次试跑。旧版窗口仍可读原主题、网址和工作草稿。再次升级时，新版删除弹窗正确显示一条手机教学记录、一项待核对试跑及原手机提示。先取消，随后确认移入回收站，再从有多条记录的回收站中单独恢复该主题。独立进程核对主题状态只变化两次，主题暂停，试跑仍待核对，未生成命令、动作或写入许可。另一独立主题在旧包中彻底删除后保留防重记录。退出后严格签名和表中四份文件摘要复验通过。本机操作使用合成数据，未连接手机或真实平台，未覆盖系统安装。

### 三类手机收件与草稿来源

从干净克隆构建 `a77f453456`，本机目录为 `apps/desktop/release/validation-a77f453456/`。Apple Silicon 轻量预览版保留 0.3.0 版本号，临时签名，未经 Apple 公证。Android 两份测试包沿用已验证的版本。进入该目录运行 `shasum -a 256 -c SHA256SUMS` 可复核，公开下载未变。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-a77f453456-local-arm64.dmg | 473094652 | `894be8fed6b56f1a5dadb1f7ad76e129f8a1add8b91e8871a6d3dd939c80a372` |
| Operations-Agent-0.3.0-a77f453456-local-arm64.zip | 479667275 | `39e673b6664bed9a9fe0a262be07ccb6d2d13abafc4b2e6fab92c9635c5e78f5` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

DMG 通过镜像校验，构建应用与 ZIP 解压应用通过清单核对和严格签名检查。源码、构建目录、ZIP 解压副本均通过默认场景与 11 个附加场景。旧版的准备和回退步骤还使用 `1992246c0c` 重建的应用环境独立验证。

[双包窗口演练](../../evals/operations_platforms/README.md#两个轻量包交替启动)共启动四次主窗口和对应包内网关。新版窗口先修复历史平台入口，再从「内容作品 → 草稿」打开 v0.3.0 创建的工作稿。移除失效引用后保存一次，回退和再升级时都能打开原稿。独立进程核对稿件修订号为 2，标题、正文、有效来源、回收站状态均保留，没有生成正式稿或排期。三类手机分享的回执和名额通过包内接口及存储验证，窗口未连接设备。退出后两份应用的严格签名与本表四个文件的摘要复验通过。未测试系统覆盖安装、跨电脑更新或真实账号。

### 历史平台入口修复与多语言隐私检查

本机留存目录为 `apps/desktop/release/validation-7a2b79d384/`。从干净克隆构建 Apple Silicon 轻量包，含两批隐私改动，版本号保留 0.3.0。仅临时签名，未经 Apple 公证。两份 Android 测试包沿用上一批。进入目录运行 `shasum -a 256 -c SHA256SUMS` 可核对四个文件。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-7a2b79d384-local-arm64.dmg | 473089648 | `5875b6920733e93b58b9eee365374609653ee2e024d5b42e19da9ff2468bbb45` |
| Operations-Agent-0.3.0-7a2b79d384-local-arm64.zip | 479662563 | `5b06799057dd3ff229fb815d02a64fa8500decef33d319f2dbe99b7a94a58a9b` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

镜像校验通过。构建目录与 ZIP 解压应用均通过严格签名和清单核对。源码、构建应用与解压应用各自完成默认场景及八个可选场景的独立进程回读，含[历史网址检查](../../evals/operations_platforms/upgrade_shortcut.py)。旧版创建的合成链接在新版本只显示首页，修复后回退再升级，平台编号、名称和另一条普通网址均保持不变。

[双包窗口演练](../../evals/operations_platforms/README.md#两个轻量包交替启动)使用从原提交重建的 `1992246c0c` 与本次 ZIP 的解压副本，在同一临时配置中交替启动四次。首次升级时，用户取消后仍只能选择改用首页，确认后恢复手动打开入口。旧版能回读首页，再次升级后新增带临时凭据的网址无法提交。两个合成标记均未出现在桌面日志中。退出后两份应用通过严格签名复验，四个文件与上表摘要一致。未测试系统覆盖安装、真实凭据或网络发布。若未确认修复就回退，旧版仍可能显示原始链接。

### 共享账号接管保护与手机线索编号

该批测试目录为 `apps/desktop/release/validation-5696de0f48/`，由独立的干净克隆从提交 `5696de0f486d7639fc71b92080fe292097bc4407` 构建。Mac 包是 Apple Silicon 轻量预览版，仍显示 0.3.0，临时签名、未经 Apple 公证。两个 Android 文件沿用已核对的收件 0.4 和教学场测试 APK。在该目录运行 `shasum -a 256 -c SHA256SUMS` 复核，未更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-5696de0f48-local-arm64.dmg | 473156641 | `ed0d1fba850d2ecee852d0a72273458275eff9ef59d68109986a63af454aa1ee` |
| Operations-Agent-0.3.0-5696de0f48-local-arm64.zip | 479643824 | `752feaf1fdfb58688efaafe9e1373e277cf3d43f28aaa2cb624ce95ec3d5033e` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

DMG 校验、构建目录和 ZIP 解压应用的清单、严格签名和包内四进程回读通过。普通工作区另用 `--web-handover` 核对同账号另一主题的接管。原始 v0.3.0 插件可读取旧命令，但申请提交被拒绝，旧审批和旧的未生效结论都不会触发重发。

再用 `1992246c0c` 与 `5696de0f48` 两份 ZIP 解压副本运行[完整应用演练](../../evals/operations_platforms/README.md#两个轻量包交替启动)。在同一隔离配置中依次打开旧版、新版、旧版、新版。四轮均启动对应版本的主窗口与包内网关，显示原主题并载入工作计划。七个附加场景和默认场景的数据库核对均通过。退出后复验两份签名及本表四个文件摘要。测试未执行系统覆盖安装、系统重启或真实账号写入。

### 多语言正文与双包回读

在两个独立克隆中从本地缓存构建 Apple Silicon 轻量包。两份 Mac 应用均显示 0.3.0，均为临时签名、未经 Apple 公证。请按目录名和摘要区分。旧包从原提交重新构建，未比对曾公开下载的原始安装文件。两组产物仅留存在本机 `apps/desktop/release/` 下的忽略目录，各自在目录内运行 `shasum -a 256 -c SHA256SUMS` 可复核。第 4 版收件 APK 与本次模拟器验收使用的安装文件相同。教学场 APK 沿用前一批，两个 APK 都使用临时测试签名。

| 子目录 | 文件 | 字节 | SHA-256 |
| --- | --- | ---: | --- |
| validation-a1f97b9bb3 | Operations-Agent-0.3.0-a1f97b9bb3-local-arm64.dmg | 473047192 | `df035e9f5ce8eeee03333de9ea7c880b0a1b1d95827465d8653e75c93b674f1d` |
| validation-a1f97b9bb3 | Operations-Agent-0.3.0-a1f97b9bb3-local-arm64.zip | 479620216 | `99a18a79a5d59cc8425ef934dac60b17b0340cb5ae49f351a56169ecf28a30c4` |
| validation-a1f97b9bb3 | share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| validation-a1f97b9bb3 | lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |
| validation-1992246c0c | Operations-Agent-0.3.0-1992246c0c-local-arm64.dmg | 472532719 | `647f714d1c87d3cb12eff75d03d0ddd8536ce514ae1c6c7a633a98400097c108` |
| validation-1992246c0c | Operations-Agent-0.3.0-1992246c0c-local-arm64.zip | 479041140 | `cc1e5c927752d5cd91cbcb1c4045bf240eb89ea8ed5bf2cb144eb43f5b264b96` |

两份 DMG 的镜像校验通过。两个构建目录和两个 ZIP 解压应用均通过清单与严格签名校验。[复现命令](../../evals/operations_platforms/README.md#两个轻量包交替启动)在两份解压应用间运行，比较同一临时配置中的四轮数据。旧包建立数据，新包升级，旧包回读，新包再次打开。每轮都用对应包内的解释器、依赖和网关。网关启动就绪并停止共四次，运行后两份应用再次通过严格签名校验。误传新包作为旧包时，在启动前拒绝。

核对通过的记录包括普通及 `/zh-Hant/` 两种搜索和文章路径、手机分享、评论冲突、排期取消、跨端计数和撤回、设备独占的未决练习卡、人工交还后的通知。旧队列未取得新写入许可。

另用[真实窗口演练](../../evals/operations_platforms/package-window.mjs)在同一临时用户目录和业务配置内依次启动旧、新、旧、新四个 Electron 窗口。由旧版创建演练主题，随后每次切换都先让对应应用打开数据库。四轮均在包内网关就绪后通过侧栏进入工作计划，看到「我的业务 / 升级前的演练主题」和「经营目标与每周复盘」。退出后核对业务记录和签名。使用上表 ZIP 解压副本，未覆盖系统安装，未连接真实平台或更改公开下载。新版为 `a1f97b9bb3`，不包含之后的手机线索编号。

### 手机交还与通知回退测试包

本轮从 `ad5508d77f72e07018d32efd3d7f8ba63beafd6f` 的干净本地克隆离线构建，保存在本机忽略目录 `apps/desktop/release/validation-ad5508d77f/`。Apple Silicon 轻量版仍沿用 0.3.0 预览版身份，临时签名，未经 Apple 公证。目录内两个 APK 沿用下方同窗口多手机测试包的原件及相同摘要。四个文件可在目录里用 `shasum -a 256 -c SHA256SUMS` 复核。没有公开发布。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-ad5508d77f-local-arm64.dmg | 473031036 | `361bbe50c1dc27d51ad25b7799683baa864dcc91e4aaaff98a3101074e132306` |
| Operations-Agent-0.3.0-ad5508d77f-local-arm64.zip | 479608150 | `e0816f306e55195ac02e14af3dd6d303dbfc42ac40bc92346534ace69ef802fb` |

DMG 校验通过。构建目录和 ZIP 解压应用均通过清单、严格签名和[四进程回读](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)。在上次四个选项基础上加入 `--notification-handover`，并指定 `--app` 和上面的完整提交号作为 `--built-from`。交还手机后，v0.3.0 调度器不会重复派发通知。旧核验不能开启重试，旧队列申请提交许可被拒绝。ZIP 解压应用另经隔离配置验证后台启动、就绪、停止和签名。测试切换了真实插件版本，完整旧应用覆盖安装与系统回滚仍待验证。

### 同窗口多手机配套测试包

ZIP 解压后的应用使用临时配置先停止该配置的 Gateway，再执行离线依赖、就绪与停止检查。启动前后严格签名校验通过。独立模拟器与桌面侧测试的范围如下。

本机忽略目录 `apps/desktop/release/validation-c9614f8993/` 留存本批 Apple Silicon 轻量测试包、营运收件和离线教学场。用 `shasum -a 256 -c SHA256SUMS` 复核四个文件。Mac 仍沿用预览版身份与 0.3.0 版本号，临时签名、未经 Apple 公证。两个 APK 均为临时测试签名，与其他签名的旧安装不兼容。未更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-c9614f8993-local-arm64.dmg | 473068969 | `9cfee588dce405a634b79edb45342dbbe2b830f92b42dee4026f0638a9b68cf2` |
| Operations-Agent-0.3.0-c9614f8993-local-arm64.zip | 479605895 | `1a76bac9bcc68075ecadbc83f79b1155614514518fbbd635b483596b4155f057` |
| share.apk | 16801 | `d39d6bbb37a792f9004f5c11d68c83386b9129b60aff83d31eb833fa11456671` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

DMG 校验、构建目录与 ZIP 解压后的清单和严格签名通过。源码与两份应用环境分别运行[四进程交替读取](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)，同时指定 `--comment-conflict --due-publications --publication-samples --lesson-board`。回退时保留一条待核对练习卡，回到新版后只接受原设备回执。重复回放没有增加许可或回执，也未生成外部命令。回读切换插件版本，完整旧应用安装、系统升级和回滚仍待验。

开发分支运行[同一窗口双模拟器联测](../../evals/operations_platforms/android-lab/README.md#同一窗口连接两台模拟器)。两个独立 Android 11 ATD 实例使用同一份收件 0.3 测试 APK。离线 Chrome 记录 27 条评论，两个系统分享文本分别为 31 条和 19 条，并发重放不累加。第一台撤回并断开后第二台仍可读取。[隔离窗口联测](../../evals/operations_platforms/android-ipc.mjs)另验模拟 USB 和 Wi-Fi 双连接、单独接管和锁屏全部撤销。收件来源未经第三方平台认证。下方 `e6591a7b5d` 桌面包尚不含多连接界面。

### 作品计数对照配套测试包

本机忽略目录 `apps/desktop/release/validation-e6591a7b5d/` 保留了同一提交的 Mac 轻量开发包和「营运收件」0.3。进入此目录执行 `shasum -a 256 -c SHA256SUMS` 可复核三个文件。Mac 包仍用预览版标识和 0.3.0 版本号，临时签名、未经 Apple 公证。配套 APK 使用一次性测试密钥。本次没有安装到用户应用目录、推送或更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-e6591a7b5d-local-arm64.dmg | 473136748 | `e67ca41d795aae0ce9702ba1ba96f3b26ba45945310a61b75a233f1ab37eebcd` |
| Operations-Agent-0.3.0-e6591a7b5d-local-arm64.zip | 479577207 | `a119144a17084f22d75eff970afa48c6e8d39a80152f94af1238cfe504641e96` |
| share.apk | 16801 | `d39d6bbb37a792f9004f5c11d68c83386b9129b60aff83d31eb833fa11456671` |

DMG 校验、构建目录和 ZIP 解压副本的清单与严格签名均通过。源码和两份应用环境分别运行[升级与旧版回读](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)，同时使用 `--comment-conflict --due-publications --publication-samples`。留存包使用 `--built-from e6591a7b5da3024b00abe499aff66041dbf9132e`。四次进程切换后，网页 27 条、手机 31 条分别保留，撤回的分享不再显示，原稿保持一次发布许可和一次额度记录。另核对了评论冲突、未入队排期和文章链接。回读切换运营插件代码，整机安装更新和旧版完整应用回滚仍待验证。

在 ZIP 解压副本中用全新临时配置与包内启动器停止该配置的 Gateway，再离线启动、检查就绪、停止并重新验签，全部通过。测试结束后保留配套安装文件，临时克隆、解压目录与模拟器已清理。

### Android 收件 0.3 测试包

本地 `apps/desktop/release/android-share-0.3-local/share.apk`，16,801 字节，SHA-256 `d39d6bbb37a792f9004f5c11d68c83386b9129b60aff83d31eb833fa11456671`。仅临时签名，未公开分发。安装在专用 Android 11 ATD 模拟器，应用身份、前台、系统分享、内容提供程序和业务库均实际核验。USB 枚举、原生弹窗确认及分享内容是测试输入。另测旧评论与文章分享均通过。需配套支持第 3 版的桌面端，`4b745d0661` 及更早的测试包没有作品计数入口。

### 含主动评论核对与冲突处理的本地测试包

构建提交 `4b745d066184ab2712f2a5a88b404944d599fb08`。Mac Apple Silicon 轻量开发包位于本机忽略目录 `apps/desktop/release/validation-4b745d0661/`。在该目录可用 `shasum -a 256 -c SHA256SUMS` 核验。沿用预览版标识 `com.jihuisoftware.operations.preview` 和版本号 0.3.0，临时签名、未经 Apple 公证，仅供本机测试。公开下载未更新。Android 收件应用无变更。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-4b745d0661-local-arm64.dmg | 473028697 | `720f813d57c9c0a7baca649f981a2c34a4db7f4b9707b23758f4eb933c845278` |
| Operations-Agent-0.3.0-4b745d0661-local-arm64.zip | 479560409 | `f51848558800d68ca1b5c4057ba18e9f779ee07f348a7d2719aeb905164d55d1` |

在独立克隆复用本机缓存离线构建。DMG 校验通过。构建目录与 ZIP 解压后的应用均通过清单、严格签名和[包内回读](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)。使用 `--comment-conflict --built-from 4b745d066184ab2712f2a5a88b404944d599fb08` 和对应 `--app` 路径，核对原未决评论、正文规则、手机资料和回执冲突。另在 ZIP 副本的新临时配置中执行后台停止、离线启动、就绪、停止与重新验签，全部通过。未安装到应用程序目录，仍待真正的新旧应用替换和换机恢复验收。

### 含公开文章协同的本地测试包

配套产物位于忽略目录 `apps/desktop/release/validation-9e0c105d73/`。执行 `shasum -a 256 -c SHA256SUMS` 可以复查本地副本。Mac 仍是临时签名、未公证的 Apple Silicon 轻量开发构建，沿用 0.3.0 版本和预览版包标识。请勿与已公开的同版本包混用。Android 包使用一次性测试密钥，不能直接覆盖其他密钥签出的收件应用。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-9e0c105d73-local-arm64.dmg | 473202451 | `1a66dece9d617fe1a4858c8897d492c6f7bf6640054bf3b03c56fda0e19cc177` |
| Operations-Agent-0.3.0-9e0c105d73-local-arm64.zip | 479527466 | `7e1365dbec5ac49f8de88b42be285d069ad75ab1100acea9615e265ba80cfd48` |
| share.apk | 16801 | `59da84e41e489a7a4fb08787e5c5639dd6ff8d1a0bc71a790d25a10b99eb5c42` |

新提交在单独克隆中复用工具缓存构建。磁盘映像、应用清单、构建目录与 ZIP 解压后的严格签名校验通过。离线 Gateway 就绪后已停止，再次验签通过。[资料回读](../../evals/operations_platforms/upgrade_articles.py)在包内 Python 另建一个隔离业务，使用合成分享、网页结构和读取回执，逐步核对正文验证记录、同址分享、来源观察、单次扣费和无新增外部命令。此处没有启动生产账户或连接第三方站点。

### 较早构建 66642a3264

在独立的 Apple Silicon 工作副本中执行 `bash scripts/build-bundle.sh --variant bundled --compact`。测试应用的包标识为 `com.jihuisoftware.operations.preview`，版本号沿用 0.3.0。下表只对应本次本地构建。文件名附加提交号以区别于公开下载，未上传任何产物。

| 本地文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-66642a3264-local-arm64.dmg | 472845677 | `ce1e2c02140f0bc2b26d2f710f71cea6d474d5e6f6cfc2618603ef0659859f13` |
| Operations-Agent-0.3.0-66642a3264-local-arm64.zip | 479393741 | `e0b32a2bd1219b51b2c245d7349603ec795dbfb58fbe9a907aadb7b631ee3383` |

1. 通过 `hdiutil verify` 与 `plutil -lint`。构建目录和 ZIP 解压后的应用均通过 `codesign --verify --deep --strict`。签名为 ad hoc，没有开发者团队标识，未经 Apple 公证。签名完整性通过不代表系统会放行。
2. 从包内运行[新旧运营插件回读](../../evals/operations_platforms/README.md#运营数据升级与旧版回读)。普通业务库保留主题、账号、资料、规则、跨端读数和原未决评论。确认仍只有一条评论命令、一次扣费，未向外部平台写入。
3. 在独立临时目录用 ZIP 中的启动器先停止该配置的 Gateway，再执行[轻量版运行检查](../../scripts/bundles/mac_compact_smoke.py)。沙箱内首次启动未成功。允许本机后台启动后，离线依赖导入、就绪检查和停止均通过。运行后再次核验应用签名通过。
4. 没有替换已安装的应用。正式发行仍需 Developer ID 签名、公证、系统安装与卸载、旧版应用内升级和回退、真实用户试点、Windows x64 和外部平台验收。旧插件回读只切换运营插件代码，两个版本共用新包的 Python 和运行时。

## 记录方法与门槛

- [后端与桌面交接](../handoffs/2026-12-19-operations-v1.md)按批次列出提交、回归范围和回退条件。同窗口多手机批次覆盖 161 个后端及验收文件的 1,361 项和 111 个桌面相关文件的 1,024 项。打包工具单测此前另有 43 项通过和 2 项非本机平台跳过。
- [隔离运行与对账](../../evals/operations_platforms/README.md)给出浏览器、USB、Wi-Fi、预算、迁移、异常回执和持续运行的复现步骤。连续运行以 `04937d21fd` 的插件快照为准。首轮北京时间 12 月 20 日 05:05:26，至少到 12 月 27 日同一时刻才能复核 168 小时。运行完成前不得勾选。该进程不覆盖之后的统计、打包或界面变更。
- [动作统计](../../plugins/operations/execution/quality.py)按已领取动作计算确认率，[通知统计](../../plugins/operations/execution/notification_quality.py)按已批准并发起执行的步骤归因。[到期排期](../../plugins/operations/execution/publication_due.py)另按小红书图文原定发布日期统计全部到期和已入队两个分母，包含离线未领取和到期后取消。安全拦截与接管信号单列。已用[四进程演练](../../evals/operations_platforms/upgrade_probe.py)验证旧插件取消排期、再升级后原到期记录保留且无重复派发。历史上被旧版覆盖的排期无法补录。目前不能用入队代替所有平台的执行条件判断，仍需其他动作的到期记录和真实试点才能验收 95% 目标。出现重复提交、越权或跨配置泄露时应停止受影响能力，保存原始凭据并人工核对。
- 新一轮真实验收需另记平台、客户端版本、设备与系统版本、业务范围、审批依据、动作与尝试编号、许可、终端实际接收次数、回执、扣费、核对时延和回滚结果。仅保存脱敏证据，不能将模拟服务接收数标为真实平台回执。

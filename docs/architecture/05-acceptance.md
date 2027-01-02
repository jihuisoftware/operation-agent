# 营运智能体验收记录

2026-12-22 · 开发分支 `operation` · 最近一次配套构建 `13b077351c94604c590e6269f52b393208c4fe1c`

**v0.5.0 为本地预览版。** 公开下载见[安装指南](../desktop-install.md)。[交付设计的 T01–T20](04-delivery.md)均有本机验证记录，仍有待验项目。正式验收范围见[增量矩阵](06-v050-audit.md)。

| 用户目标 | 本机已有证据 | 距离实际使用还缺什么 |
| --- | --- | --- |
| 自主学习新平台 | 十三站搜索演练、栏目入口识别、人工选择分类、正文示范、换词验证和回退 | 未内置网站仅支持部分公开只读页面。登录后流程、更多布局和真实写入需要独立验证及授权 |
| 持续调整运营计划 | 按来源、观察期和预算提出建议，证据变化后撤回 | 真实运营效果、人工纠正次数、服务商账单与缓存命中 |
| 手机经 USB 或 Wi-Fi 与电脑协作 | Android 模拟器已验证素材、线索、稿件建议和受控应用教学 | 真机双通道切换、锁屏、接管、撤权和不同厂商系统差异 |
| 网页和多手机共同发帖、评论 | 练习板三端互斥、合成网页提交、丢失回执后核对 | 真实手机平台的发布与评论执行、结果核对、同账号防重和多账号试点 |
| 长期运行与交付 | 本地包升级回退、受控故障演练，[早期快照因时钟差中断](06-v050-audit.md#首轮技术债) | 跑满 168 小时，对最终候选版本复核，覆盖安装、跨机器恢复、签名公证和实际用户试点 |

## 验收矩阵

| 编号 | 可复核的结果 | 尚待验证或实现 |
| --- | --- | --- |
| T01 | [三方并发](../../tests/plugins/test_operations_phone_lessons.py)仅一方成功。[两台 Android 11 模拟器与本地网页练习板](../../evals/operations_platforms/android-lab/dual-board.mjs)分别验证网页与手机先领取。两轮各有一份许可、一份回执，Android 新增卡片分别为零张和一张。丢失存卡响应后重启原应用，重复核对不新增卡片。 | 两台真机与真实网页平台的提交互斥。练习板使用合成账号和素材，网页侧为本地接口请求，没有对外发布。 |
| T02 | [断线演练](../../evals/operations_platforms/write-attempts.mjs)两客户端发布、三客户端主动评论，各领取、许可、扣次一次。点击前后断线分别收到 0 和 1 次提交，没有自动重试。[发布](../../tests/plugins/test_operations_write_attempts.py)和[评论](../../tests/plugins/test_operations_comment_receipts.py)核对原尝试。评论最终回执丢失时，重开后可由已验证的步骤确认原评论。 | 合成页面与桌面协议，真实平台的结果查询与弱网下迟到时序待验。 |
| T03 | [素材跨通道核对](../../apps/desktop/electron/android-export.test.ts)忽略过期 USB 响应。练习板和主动评论旧回执不能释放新租约。[换客户端核对](../../evals/operations_platforms/write-attempts.mjs)只记录重新载入后才出现的同文候选，未确认成功或重发。 | 真机换线、切换业务和手机应用重启同时发生。 |
| T04 | [实际账号台账](../../tests/plugins/test_operations_principal_ledger.py)覆盖槽位切换、原账号恢复、额度、身份不明与旧客户端。[跨位置接管](../../tests/plugins/test_operations_phone_scope.py)核对同平台实际账号、旧租约排空、旧登录不能授权新任务、不同平台同编号隔离及多步骤通知中断。 | 多个真实账号、不同平台的稳定标识及并行隔离。 |
| T05 | [窗口绑定](../../apps/desktop/electron/android-usb-session.test.ts)、[远程路由](../../apps/desktop/electron/desktop-remote-route.test.ts)及[隔离窗口](../../evals/operations_platforms/android-ipc.mjs)验证归属和拒绝远程操作。 | 原生焦点、确认框与实机连接的组合。Electron 联测使用模拟焦点。 |
| T06 | [手机接管](../../tests/plugins/test_operations_phone_control.py)、[睡眠与重验](../../tests/plugins/test_operations_sleep.py)和[网页跨主题接管](../../tests/plugins/test_operations_web_handover.py)覆盖接管、窗口过期和迟到回执。另见[手机试跑和存卡前的核对](#手机试跑和存卡前的核对)。[旧读取失效](../../tests/plugins/test_operations_phone_reads.py)验证私信、通知、采集与动作核对不能沿用旧请求，保留登录探测和在途提交回执。[通知交还联测](../../evals/operations_platforms/notification-handover.mjs)在手机与网页两条路径验证定时和直接重试均不能写入，离线 Chrome 只读确认手动回复。 | 真实睡眠、系统验证页、手机触摸、敏感应用和厂商差异。 |
| T07 | [共享收件](../../tests/plugins/test_operations_shared_inbox.py)覆盖相反到达顺序、并发、弱匹配、单次回复和主题隔离。[双机联测](#手机评论编号与撤回确认)核对同一通知下两部手机各自的回执、撤回和网页处理记录。[无编号评论](../../tests/plugins/test_operations_comment_comparison.py)仅保留可撤销的人工对照，无法增加网页来源或授权回复。 | 真实设备上的平台分享字段缺失及多账号误关联率。 |
| T08 | [素材撤回](../../tests/plugins/test_operations_asset_consent.py)、[搜索撤权](../../tests/plugins/test_operations_search_lessons.py)与[写入准入](../../tests/plugins/test_operations_write_attempts.py)覆盖许可前撤回与已提交事实保留。[提交前复核](../../tests/plugins/test_operations_submission_authority.py)覆盖新旧执行器中切回原账号、网页交还、旧许可重放与断线后回执。 | 跨端切换、撤销与平台实际提交之间的竞态。不能撤回已发生的外部动作。 |
| T09 | [原图传输](../../apps/desktop/electron/android-export.test.ts)和[本地文件演练](../../evals/operations_platforms/android-files.mjs)验证摘要、碰撞、中断、文件已变化及局部清理。[授权复核](../../tests/plugins/test_operations_phone_export.py)覆盖账号、主题、接管和共享素材撤回。[Android 11 模拟器](../../evals/operations_platforms/android-lab/README.md#素材传输与换线)在确认期间切换账号或主题再切回，均未开始写入。[手机预览](../../evals/operations_platforms/android-lab/README.md#待审核稿件的单次预览)验证合成待审核稿件、写入响应中断、页面失焦、过期编号和摘要错误。仅传文字，未生成发布命令或许可。[第 6 版手机反馈](../../evals/operations_platforms/android-lab/README.md#手机标记稿件修改建议)验证标题与正文第 2 行建议只登记一次。登记响应中断后只读回执。[后台测试](../../tests/plugins/test_operations_draft_feedback.py)覆盖多条建议、重新核对、修改和回收。[编辑器定位](../../evals/operations_platforms/android-lab/marked-editor.mjs)从同一主题的私有接口取得标记，在离线 Chrome 中分别选中原稿标题和第二行正文，末尾有图时定位也未触发写入。[交审复核](../../tests/plugins/test_operations_feedback_submission.py)验证并发建议、正文不变时保留建议及旧确认失效。模拟器两轮均由写稿接口拒绝未确认的更新，核对后各替换一次，未授权发布。 | 预览使用合成 USB 枚举和桌面确认，需验证真实设备和无线环境。真机相册、系统授权、存储空间不足与不同文件系统。 |
| T10 | [受限读取器](../../apps/desktop/src/plugins/operations/search-lesson-reader.test.ts)与[浏览器演练](../../evals/operations_platforms/search.mjs)在十三个合成站点、七种布局检查入口、敏感页、语言路径、改版和 POST 冻结。核对许可期间即使网址未变，也会在访问前复查表单及页面风险。十三站均覆盖明确加载标记与[动态搜索列表](#动态搜索列表)。检查加载状态后、读取结果前撤权均停止。首站持续加载时保留已通过的试跑。明确标记的推广卡片、透明链接和隐藏的空状态不作有效证据。[规则回退](../../tests/plugins/test_operations_search_lessons.py)覆盖结果区变化、跨语言改版、重音等价和重新验证。[公开正文](../../evals/operations_platforms/article.mjs)核验同号不同语言的识别与隔离。 | 长时间静止后才更新的动态网页、更多真实平台、恶意页面以及需要登录的流程。 |
| T11 | [字段检查](../../apps/desktop/src/plugins/operations/search-discovery.test.ts)与[离线 Chrome](../../evals/operations_platforms/search.mjs)发现伪装成搜索的验证码框时没有读取输入值。多语言敏感正文不离开嵌入页，[桌面复核](../../apps/desktop/src/plugins/operations/article-reader.test.ts)未调用截图。[隔离接口测试](../../tests/plugins/test_operations_lesson_privacy.py)用合成标记检查主题、目录、日志、业务备份与动作诊断，并阻止模型调用。[手机教学](../../tests/plugins/test_operations_phone_lessons.py)拒绝原始字段。 | 更多语言、无标签敏感内容、真实设备及系统日志和缓存仍待验。 |
| T12 | [版本回退](../../tests/plugins/test_operations_search_lessons.py)验证漂移冻结、恢复后重新试跑和许可失效。[改版后重新探索](../../tests/plugins/test_operations_search_repair.py)核对换号再切回、许可释放、旧预约取消、候选不计入试跑。[六进程回退](../../evals/operations_platforms/search_repair_rollback.py)分别回读冻结与已更新但未验证的规则。[主动评论](../../tests/plugins/test_operations_comment_receipts.py)在控件不明时持久暂停，原结果未知时只允许核对。[离线 Chrome 联测](../../evals/operations_platforms/README.md#写入领取与断线验证)许可前和许可后改版均零点击。前者经单独确认，换目标并新领许可后一次本地点击和一条匹配回执。[图文发布](../../tests/plugins/test_operations_publish_layout.py)与评论独立暂停，图文编辑页用一张本地图片验证，许可前后两次改版均零点击。[普通与视觉路径](../../apps/desktop/src/plugins/operations/browser-simulation.test.ts)覆盖控件移除和角色变化。[按原记录核对](../../tests/plugins/test_operations_layout_navigation.py)验证跨筛选与分页查找、主题隔离、立即发布和排期保护，恢复后未开始的稿件按原审批版本仅执行一次。[中断恢复](../../tests/plugins/test_operations_publication_recovery.py)验证暂停时不消耗一次恢复机会。 | 仅覆盖内置主动评论与图文发布的合成页面，视觉坐标使用受控输入。未验证真实平台、其他写入流程或旧客户端。新网站仍只读，不能由搜索教学获得写权限。 |
| T13 | [交叉演练](../../evals/operations_platforms/worker-versions.mjs)在四组新旧执行组件和后端上验证登录与采集。旧组件连接新后端另跑两组通知回复，确认正常只提交一次、接管后零发送和零重复调度。另见[命令协议](../../tests/plugins/test_operations_execution_contract.py)和[网页读取](../../apps/desktop/src/plugins/operations/read-search.test.ts)。[改版暂停回退](../../evals/operations_platforms/README.md#页面暂停期间回退)分别以 v0.3.0 插件归档和原测试包内运行时回读同一临时主题库。图文和主动评论在改规则前后均不能新增，已有排队稿件不能领取，只读账号检查仍可用。 | 两个完整安装包的原生宿主跨版本写入和真实系统授权。v0.3.0 的多步骤通知只能按剩余次数复核。 |
| T14 | [预算进程中断](../../evals/operations_platforms/budget-recovery.py)验证 3 个中断进程、迟到证据及 3 次重放。最后 4 次扣费，已知 42 Token，2 项不完整，1 项有价格。[日报按完成任务归集](../../tests/plugins/test_operations_task_consumption.py)覆盖失败消耗、缓存、跨日生图和不同币种，部分价格不推算均费。 | 服务商真实账单、实际模型缓存及等质量成本对照。 |
| T15 | [迁移与回退](../../evals/operations_platforms/portable-rollback.py)在首个库落盘后中断，恢复时保留 1 项未决且没有可执行命令。旧插件拒绝受保护的迁移目录。[格式 3](../../tests/plugins/test_operations_portable_layouts.py)另测待核对评论和页面暂停同时恢复，两个旧版读取器均拒绝该目录与备份。分别核对原结果和页面后，命令和许可均为零。[双包窗口回读](../../evals/operations_platforms/README.md#两个轻量包交替启动)在同一临时配置中交替启动两个版本的 Electron 主窗口与包内后台，验证升级、回退、重新升级。[旧稿来源修复](../../evals/operations_platforms/upgrade_draft.py)保存一次，保留正文与有效来源，未产生交审和排期。[通知回退](../../evals/operations_platforms/upgrade_handover.py)验证交还手机后 v0.3.0 不会重新派发、开放旧重试或许可旧队列提交。 | 覆盖安装、系统重启、正式发行包及系统级回滚。回退前先交还手机。 |
| T16 | [固定会话](../../tests/plugins/test_operations_session_authority.py)验证模型切换不重写原前缀，撤权、关闭和登录切回后旧调用失效。 | 真实服务商缓存命中和计费。 |
| T17 | [账号轮询矩阵](../../evals/operations_platforms/poll-results.json)覆盖 1、4、8 主题及 1、2、3 客户端。[轻量包 HTTP 验证](../../evals/operations_platforms/README.md#轻量包内的-http-轮询)中，三客户端轮询八主题，1,120 轮负载下其余七个主题各完成 70 条命令，最长等待八轮。 | 三台物理终端、跨主机网络、后台任务同时运行及长时间写锁争用。 |
| T18 | [改排边界](../../tests/plugins/test_operations_plan_limits.py)验证停运跳过、账号与技能缺口、过期结果作废、学习问题与改排一起回滚。搜索试跑的新反馈在生成期间到达时，过时的改排也不会写入。[补录与回滚](../../tests/plugins/test_operations_metric_corrections.py)覆盖生成中导入同刻冲突的手机读数，以及每周判断写入失败时回滚待办和学习问题。[决策依据回归](../../tests/plugins/test_operations_decision_guidance.py)覆盖初设目标、改后还原、撤回跨期试验、删除本轮经验、到期复盘变化以及周判断并发写入。 | 实际业务中的建议有效性与纠正次数。 |
| T19 | [跨端读数](../../tests/plugins/test_operations_metric_samples.py)按身份、口径、窗口和采样时刻去重，同刻冲突排除出均值。[网页采样](../../tests/plugins/test_operations_publication_metrics.py)与[手机分享](../../tests/plugins/test_operations_phone_metrics.py)分别保存。[离线 Chrome 与 Android 11 联测](../../evals/operations_platforms/android-lab/metrics.mjs)同一作品网页 27 条评论、手机文本 31 条，分别保留。缺失、精确零值、重复接收、撤回、失焦和时钟偏差有独立检查。[试验复盘](../../tests/plugins/test_operations_operator_acceptance.py)验证两个 168 小时观察期只重叠一秒也不能产生改排建议。[跨时区与重启验证](../../tests/plugins/test_operations_metric_windows.py)覆盖恰好满期、时刻不全、旧记录缺字段和保留人工选择。[补录与后续建议](../../tests/plugins/test_operations_metric_corrections.py)验证同一作品跨稿件补录、引用超出展示范围、相同时间读数冲突时停用旧周判断，其他账号和口径保持独立。 | 使用合成页面和文本，手机端核对了系统分享，来源未经平台认证。实际平台布局、受限链接、第三方原生 App 自动采样、真实设备时钟与口径仍待验。 |
| T20 | [解绑与重连](../../apps/desktop/electron/android-wifi.test.ts)覆盖失效扫描、续租、清理摘要、配置隔离以及保留待核对传输和接管。 | 真机撤销系统调试授权、应用重装、旧系统备份恢复及跨电脑验证。 |

## 手动平台的前台预约

开发分支支持[临时待读](../../tests/plugins/test_operations_reading_list.py)。只有明确勾选后，原窗口才保留早期时段可用的公开路径。同一编号后来变成控件、尾斜杠改变或缺少可靠链接时，旧路径失效。按原主题、账号、窗口、版本、日期与精确路径核对，每个早期时段只可派发一次。独立预览沿用原观察来源，不复用先前的搜索许可。

[离线 Chrome](../../evals/operations_platforms/search-schedule.mjs)在第一轮记录一条未入库的结果，第二轮已经没有此链接。用户核对后仅访问一次，独立预览后仍无资料。确认入库后有一份正文和一次采集扣次。[双进程回退](../../evals/operations_platforms/search_series_rollback.py)使用上一版 `be72b1d280` 的插件归档，上一版不能领取、推进或提交待读预约，也不能代为打开、预览或保存。该项未使用真实站点、真机或正式安装包。

开发分支支持[跨轮复用已确认入库的同址资料](../../tests/plugins/test_operations_search_materials.py)。按首次入库内容标识、当前账号、主题、网站和本组复核，不把新入库版本替换进旧记录。撤销手机线索或更改复用状态后，旧确认失效。每次只操作一份资料，取消复用不会删除资料。

[离线窗口演练](../../evals/operations_platforms/search-schedule.mjs)中第一轮的同址资料没有出现在后两轮，仍可在本组查看。丢失加入长期素材的响应后重新读取状态，再取消复用。全程只有最初入库的一次正文读取和一次采集扣次。[跨版本核对](../../evals/operations_platforms/article_rollback.py)分别用 `c434aef98d` 源码归档和核对摘要、签名后的原包后台保存文章。新版确认复用并取消，旧版不能代为确认。未覆盖真实网站、真机或正式发行。

开发分支增加[当日分时预约](../../tests/plugins/test_operations_search_series.py)。原窗口确认全部时段，前一轮有有效回执且仍有新增结果时才取得下一个时段的凭据。按本组出现过的作品编号去重，支持识别新增的可打开链接。[窗口测试](../../apps/desktop/src/plugins/operations/search-series.test.tsx)覆盖缺少回执、下一时刻被替换和退出窗口。没有跨日、静默后台或自动入库权限。

离线 Chrome 在真实时钟下确认四个时段。第二轮新增一条，第三轮调换顺序后识别为零新增，第四个时段无搜索请求。[双进程回退](../../evals/operations_platforms/search_series_rollback.py)使用上一个支持单次预约的版本 `4bd8b008d8` 的源码归档。两轮均拒绝旧版领取、三个阶段的许可和最终回执。真实站点列表变化、真机及外部网络仍待验。

开发分支提供[今日预约](../../plugins/operations/search_schedule.py)。仅限启用资料采集的主题、已验证规则和明确指定的一次关键词搜索。[定时与授权测试](../../tests/plugins/test_operations_search_schedule.py)覆盖开始过早、跨分钟、规则或主题变化、撤销后旧确认、窗口重连、两个计时回调同时触发、夏令时切换和派发前复核。只有原窗口保有本次执行凭据。等待期间没有账号占用，今日安排只呈现最近一次预约的时间、状态和数量。

[真实时钟演练](../../evals/operations_platforms/search-schedule.mjs)使用离线 Chrome、合成页面和临时业务。第一次取消，第二次到达预约时间后发出一次 GET，今日安排显示 1 条结果，未打开文章或入库。[跨版本演练](../../evals/operations_platforms/article_rollback.py)分别使用 `c434aef98d` 源码归档及验证 ZIP 摘要和签名后的包内后台。旧版均不能接手预约的三个阶段或确认结果，新版完成一次。未验证真实平台、系统待机后恢复或跨电脑运行。没有后台自动浏览或周期采集权限。

## 公开正文教学验收

### 确认正文步骤前复核版式

2027 年 1 月 2 日，基线 `2e4f7f4cb2`，实现 `876ca1486e`。原版在识别后屏蔽来源链接仍可保存正文规则。新版在确认前复核同一搜索、窗口、原文路径及页面结构，首次识别不能直接保存。复核单独取得五秒许可，不延长最初 90 秒。版式不一致时保留原版及其验证记录，复核本身不计作试跑。

- [后端回归](../../tests/plugins/test_operations_article_recheck.py)覆盖来源屏蔽、路径、版式、许可顺序、登录切换、原期限和重复提交。[桌面回归](../../apps/desktop/src/plugins/operations/article-teaching.test.tsx)覆盖同址变化、前台中断、凭据替换和旧后台。旧后台只由新版桌面重新观察并比较，两端均升级后才会在后台绑定两次识别。
- [离线 Chrome](../../evals/operations_platforms/article-receipt.mjs) 在合成页面原网址替换文章容器、插入密码框，两次均停止。页面恢复后重新示范，后台只接收一次保存，另两篇文章验证后才允许预览。入库断线核对仍通过。
- [八进程回退](../../evals/operations_platforms/article_layout_rollback.py) 分别在首次候选、观察完成和复核完成时切换旧插件，旧版都不能推进新版的确认。重新升级后新版保留旧规则的历史，新版本从零起完成两次独立试跑。未入库、扣额或外发。
- 定向后端 9 文件 118 项、桌面 6 文件 235 项、项目 12 项检查、TypeScript、ESLint 与桌面构建通过。另复跑搜索修复和正文回执，三组共 20 个离线进程。未运行小红书相关测试或真实站点验收，未重打安装包。

### 网页正文入库回执

2027 年 1 月 2 日，基线 `8630afc7ef`，实现 `95c854eb9f`。对自定义网站的普通搜索和待读文章，保存响应丢失或不完整时，支持新版协议的桌面只核对一次原回执。核对使用原搜索、预览凭据和内容摘要，不再次发送路径、标题或正文，不读取网页。入库和核对均校验当前来源。旧版没有记录的回执不能推断成功。

- [后端回归](../../tests/plugins/test_operations_article_receipt.py) 验证只读数据库、原窗口和账号、原 90 秒期限、资料私有化和改动、待读清除。相同来源编号下的正文已变化时，不允许把新阅读证据关联到旧记录。
- [桌面回归](../../apps/desktop/src/plugins/operations/article-receipt.test.tsx) 核对成功、丢失、不完整、摘要不符、会话改变、导航和旧协议。即使回到同一地址，离开原页面后也不得依据旧回执确认。未确认时查看当前主题的资料库。
- [六进程演练](../../evals/operations_platforms/article_receipt_rollback.py) 交替运行基线与当前插件，核对旧版拒绝重复写入、新版回读不改变证据数、旧版新预览使原回执失效。最终只有一条来源、一次本地采集扣额、一条搜索观察和两条独立确认的阅读观察。另验[搜索改版修复](../../evals/operations_platforms/search_repair_rollback.py)六步回退。
- [无头 Chrome 联测](../../evals/operations_platforms/article-receipt.mjs) 使用真实桌面读取器和临时 FastAPI 接口完成搜索、示范、两篇独立试跑和第四篇预览。主动丢弃已提交的首次响应后，桌面一次只读核对拿到同一来源编号，没有再次执行页面脚本、导航或重传正文。
- 定向后端 8 文件 112 项、桌面 5 文件 230 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅测试本地合成站点，不涉及真实账号、付费模型或外发。未生成新安装包。

### 打开单篇与正文版式

开发分支在搜索与正文都验证通过后，可按用户选择的结果[核对并打开单篇文章](../../plugins/operations/article_navigation.py)。[离线 Chrome](../../evals/operations_platforms/article.mjs)在日文社区栏目对照一条合成手机分享和入库资料，同编号论坛文章和广告没有进入选择列表。把原链接改成下载控件后没有访问详情。恢复原链接并重新确认后，一次站内访问落到目标地址，独立预览未额外访问页面。

[后台测试](../../tests/plugins/test_operations_article_open.py)覆盖许可过期、停用、设置修改、旧搜索结果、敏感标识、两种路径尾缀与许可响应丢失。取得打开许可的搜索无法再次派发。[桌面测试](../../apps/desktop/src/plugins/operations/article-navigation.test.tsx)覆盖用户取消、页面或控件变化、跳转地址不符和迟到回复。没有自动预览、采集或写入。尚未核验真实站点重定向、真机分享与实际网络时延。

[双进程核对](../../evals/operations_platforms/article_rollback.py)分别使用 `c434aef98d` 插件归档和经过摘要、签名校验的包内后台。两轮旧版均拒绝单篇打开请求，也不能在新版发放许可前后使用同一编号读取正文。新版登记到达后同一次搜索无法再次派发，已有资料、采集扣次和核对结论不变。

网站入口另做[接口与旧配置测试](../../tests/plugins/test_operations_manual_platforms.py)及[跨版本窗口组件演练](../../evals/operations_platforms/worker-versions.mjs)。当前后端拒绝含常见凭据的新增链接，旧版后端返回的合成令牌也未进入新版目录缓存或网页请求。修复只接受同一站点的首页，保留已验证的规则，阻止修复前的导航许可和正文预览继续使用。计划仅向模型提供待核对的入口数量。覆盖合成样本，未覆盖所有网站的自定义链接格式。

在 `13b077351c` 包之后的开发代码中，[目录刷新测试](../../apps/desktop/src/plugins/operations/workspace-refresh.test.ts)先复现已保存的平台与通知选择等待旧目录、已改名主题被旧值覆盖。修复后，保存结果立即可见，同时接收旧请求中的其他账号状态。下一轮正常刷新可重新同步。另用[离线 Chrome](../../evals/operations_platforms/platform-recovery.mjs)延迟两次目录响应，丢弃第二次添加的成功回执。两个入口各写入一次，手动核对后没有重复提交。测试替换了宿主控件和图标，未验证真实 Electron 中首次添加超时的具体成因。

T10–T12 已延伸到手动打开的公开详情页。[`9441363579` 测试包](#分区搜索与正文教学)包含分区搜索与正文教学。上一份 `cfcb77a33f` 测试包和 `04937d21fd` 连续运行快照不含这两项功能。

- [Chrome 演练](../../evals/operations_platforms/article.mjs)的默认组覆盖三种版式与两种路径的六组组合。每组执行搜索、一次结构示范、两篇独立试跑、第四篇预览与确认入库。正文检查自身没有新增站点请求。敏感内容未返回预览，版式变化冻结正文。
- [协议 2 分区正文](../../apps/desktop/src/plugins/operations/article-reader.ts)要求主区域内只有一篇文章，页头内有唯一标题，正文是单独标记为 `articleBody` 的区块。标题或正文区重复、段落跨区时不取正文。原版式的读取许可不能沿用。仅支持协议 1 的旧窗口不会显示这条规则的读取入口。回退后仍需重新试跑。
- [协议 3 演练](../../evals/operations_platforms/article.mjs)用五种新增版式各走 `/post/` 与 `/ja/post/`，共十组。文章内可使用页头加直接段落、直接标题加标记正文。主区域还可使用相同两种组合，或页头加标记正文。测试替换为另一种同样支持的版式，原许可仅返回结构变化，未提取文字。示范、两次独立试跑、署名核对、敏感字段拒绝、第四篇单独保存通过。
- [回读演练](../../evals/operations_platforms/article_rollback.py)分别使用 `13b077351c` 归档插件和核验过 ZIP 摘要及签名的包内后台。旧后台能恢复原先支持的版本，不能从编号历史启用新增的主区域页头加标记正文。切回开发代码后可找回该版式，试跑为零，旧结果不能读取。未写入资料或占用额度。本轮能力未打进旧包。
- [窗口测试](../../apps/desktop/src/plugins/operations/article-reader.test.ts)验证演示和试跑不取正文，切页、敏感表单和取消会中断。[后端测试](../../tests/plugins/test_operations_article_lessons.py)验证来源归属、确认后入库、摘要不匹配、规则撤销、额度和版本回退。当前只处理选定路径及纯文字文章，真实站点与更多敏感场景待验。

### 正文稳定与读取许可

[配套源码](../../apps/desktop/src/plugins/operations/article-reader.ts)在示范、试跑、预览及署名核对时先等待主区连续 400 毫秒无相关变化，再申请一次读取。等待预算为 2.6 秒，不能延长原许可。[后台回归](../../tests/plugins/test_operations_article_lessons.py)覆盖跳过复核、重复请求、更换文章和删除规则。[署名核对](../../tests/plugins/test_operations_trial_byline.py)在有新读数时拒绝继续，准备阶段不提供作者核对所需的挑战值。

[离线 Chrome](../../evals/operations_platforms/article.mjs)在基础六组和新增十组版式与路径组合上检查撤销、连续修改段落、异步修改署名和日期。等待阶段未返回正文，撤销后不生成预览。带加载标记的页面持续忙碌时停止。证据来自源码，不覆盖先前安装包或真实平台。页面若长时间静止才加载新内容，仍需按实际页面复核。

### 正文许可跨版本回读

开发分支新增[按编号回退正文版本](../../tests/plugins/test_operations_article_versions.py)和[桌面确认](../../apps/desktop/src/plugins/operations/article-versions.test.tsx)。在[离线 Chrome](../../evals/operations_platforms/article.mjs)的日文社区栏目里冻结已验证的分区正文，分别重新示范主区域和单篇文章，拒绝回退到未验证的第二版。选第一版后生成第四版，旧搜索结果无法使用。重新搜索并通过两次试跑后才返回预览。

用 `c434aef98d` 归档插件和核验过 ZIP 摘要及签名的原包后台分别重跑[跨版本验证](../../evals/operations_platforms/article_rollback.py)。旧版执行的重新示范可由新版查到历史。回退后旧版不能复用先前的搜索结果，旧版删除正文步骤时新版历史一并清空。原资料、采集扣次和试稿核对结论均未变化。未验证真实平台改版和跨机升级。

T11、T15 的[双进程演练](../../evals/operations_platforms/README.md#正文许可跨版本回读)使用同一临时业务、同一窗口和未过期的五秒许可。分别以 `c434aef98d` 的插件归档和验签后的 Mac 包内后台验证。旧程序无法使用新版准备中的编号生成预览或记录署名判断，也不能在复核后代替新版接收结果。新版正常核对时新增资料和扣次均为零。旧版另行发起并确认的预览可保存一次，扣一次采集额度。

[接口回归](../../tests/plugins/test_operations_article_lessons.py)验证准备和读取两阶段都能取消，切换主题后仅接受一次清理，旧请求不能恢复。验证针对本次代码签发的请求，未覆盖系统安装、真实平台或此前版本已发出的许可。

### 教学入口和首次心跳

在 `13a94da0bf` 的真实窗口两次遇到首页已打开、首次「学习搜索」尚未取得窗口许可的情况。等待后再次请求只读状态，才能完成搜索、正文验证与入库。开发分支改为根据当前账号的只读终端回执展示教学入口。普通心跳保留教学进度，连接代次改变或终端不可用时旧面板退出，手动浏览保留。后台仍逐步核对权限。

[执行组件测试](../../apps/desktop/src/plugins/operations/worker.test.tsx)在基线上发现尚未连接就能点击，新版覆盖首次连接、同一代心跳、重连与失效。[`62a9439f58` 安装包演练](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)在正常和改版两轮均首次点击成功。首轮诊断期间还观察到内置平台的首次登录检查在搜索后到达，旧搜索许可按设计失效。演练现只读等待该检查完成后再发起单次搜索。[后台回归](../../tests/plugins/test_operations_article_lessons.py)另核对首次登录观察到达后，旧搜索和待保存预览都不能使用。登录状态没有改变的重复观察不影响新预览。

### 搜索结果区、推荐内容与手机分享

开发分支使用[网页读取器](../../apps/desktop/src/plugins/operations/search-lesson-reader.ts)识别唯一的搜索结果区。本次在[十三个离线站点](../../evals/operations_platforms/search.mjs)上运行真实 Chrome，十个分区站点都把同类推荐内容放在结果区外。推荐内容前后移动不影响试跑，结果区显式为空时也不会取区外编号。分区变成普通页面后，助手在提取编号前停止，重新示范和验证后才可继续。后台接受固定的布局名，不保存区域标题、选择器或网页脚本。

[正文演练](../../evals/operations_platforms/article.mjs)核对区外文章没有进入最近结果，也无法直接取得后台的正文示范许可。使用两个隔离的 Android 11 模拟器、收件 0.4 和日语路径，按[双机步骤](../../evals/operations_platforms/android-lab/README.md#同一窗口连接两台模拟器)运行普通分享和争用最后一个名额两轮。核对同址关联、分别编号、单条撤回和另一台重放。第二轮预置 99 条，丢失一次回执后核对原编号，清理后下一份为 101。USB 枚举和确认由测试程序提供，未使用真实设备。

[四进程回读](../../evals/operations_platforms/upgrade_articles.py)在源码模式新增 `--region-articles`。用 v0.3.0 回读正文后重新升级，搜索结果范围、分区正文协议、手机关联、一次扣费和网页观察记录均保留。旧版不执行新规则。已在打包版进程中复核。较早的开发版不认识两个新增布局名，回退到这些开发版时技能目录可能无法显示。

结果区识别目前只接受固定的中、英、日、韩文区域标签。一个主区域内最多检查 64 个分区，其中带名称或直接子标题的分区最多 16 个，目标区超过 256 个候选链接时停止，最多查看前 50 个链接并返回 5 个不同的公开作品编号。可直接标记、引用当前区域内唯一可见的纯文字标题，或单独使用分区开头的纯文字标题。引用失效、标题重复或引用区外节点时停止。

[推广标记检查](../../apps/desktop/src/plugins/operations/lesson-placement.ts)在读取链接前排除显式标记的广告、赞助或推荐卡片，含同一卡片上未单独标记的其他链接。十三站各换词一次，只改变推广链接，后台均拒绝将其算作第二次成功。九组正文演练另检查推广编号不能取得示范许可，详情页临时标出推广时不生成预览。未标记的推荐仍可能混入，未知标记和真实网站待验证。标题引用与推广识别为 `9441363579` 构建后的新增能力。

### 栏目文章与手机分享

第九组[正文演练](../../evals/operations_platforms/article.mjs)使用日文社区路径。两次独立试跑后，社区和论坛相同的末段编号仍对应两个目标。论坛页面不能沿用社区的正文规则。社区文章完成预览、入库和试运营记录核对。[接口测试](../../tests/plugins/test_operations_phone_articles.py)覆盖有无语言和栏目、最长作品编号、导航与编辑入口拒绝。

[双机联测](../../evals/operations_platforms/android-lab/README.md#栏目文章与双机分享)使用第 10 版「营运收件」。两台 Android 11 模拟器各分享同一篇社区文章，登记两条独立线索并关联一份网页资料。重放未重复登记，撤回第一条后第二条仍可用。手机分享论坛同编号文章时未向后台登记。另复测旧语言路径、预览与修改标记、改写后的实际回复核对、双机与网页计数对照。设备枚举、确认、账号、触控和平台页面均为测试输入，未验证真实手机、真实平台及无线环境。

本机测试包保存在 `apps/desktop/release/validation-inbox-10-aad4965f6e/share.apk`，SHA-256 为 `aad4965f6e70f2b328b05eb393672169d840d875027ef0853938268e3104a556`。APK 使用一次性测试签名，版本名为 `0.10`。首轮使用开发分支桌面代码。随后在[栏目教学预览包](#v040-栏目教学与手机文章预览)完成重启和回退验证。

### 预约搜索断线与重启

2027 年 1 月 2 日，基线 `e0e44b4dbb`，实现 `03fe346230`。旧版在搜索完成后丢失响应时，会保留一条没有桌面执行凭据的等待记录。新版按原请求或刚完成的搜索撤销对应的待执行时段。已完成记录保留，状态查询不补发凭据。若取消也未送达，重新打开「学习搜索」可核对并手动取消，未取消的等待项到期失效。

- [后端回归](../../tests/plugins/test_operations_search_interruption.py)覆盖首次预约、普通分时、待读分时、错误窗口、同窗口新预约和领取与取消竞争。旧版 4 项复现失败，新版含并发用例共 5 项通过。新旧插件在同一隔离库做[五进程演练](../../evals/operations_platforms/search_interruption_rollback.py)。旧版已领取并推进的时段不受迟到清理影响，重启后仍能撤销对应的后续预约。未遗留账号占用、外发指令或扣额记录。
- [离线 Chrome](../../evals/operations_platforms/search-schedule.mjs) 使用真实时钟、临时业务与拦截返回的合成页面。`--lost-series` 在后台提交后丢弃两次响应，重开面板核对到一条已完成记录，到下一时段没有第二次搜索。`--series` 正常预约四次，第三次仅顺序变化，第四次未执行。
- 后端 11 文件 129 项、桌面 8 文件 278 项、TypeScript、改动文件 ESLint、项目 12 项检查及桌面构建通过。未验证真实断网、真实账号或安装包。小红书及混合测试继续暂停。

### 确认搜索候选与预约改版报告

2027 年 1 月 2 日，基线 `e3a87f1aa0`，实现 `b7b3d27a16`。普通搜索页在确认前也要重新核对搜索条件、结果布局及有序编号。分类选择绑定原窗口和原地址，切页、同址重载或会话变化会清除原候选。校验摘要只在桌面内存中保留，不随建议或保存请求传递。

- [桌面确认](../../apps/desktop/src/plugins/operations/search-confirmation.test.tsx)验证同数量替换、换序、换词、分类、敏感页面、刷新期间的迟到结果及改版回执丢失。[离线 Chrome](../../evals/operations_platforms/search.mjs) 的 13 组合成页均验证替换一条链接后拒绝保存，数量未变、未导航或写入规则，恢复页面后重新核对通过。
- [预约回归](../../tests/plugins/test_operations_search_drift_window.py)覆盖单次和分时任务的时限、设置变化与有效改版。四进程[新旧插件演练](../../evals/operations_platforms/search_drift_window_rollback.py)在原窗口租约仍有效时模拟预约超时，迟到报告不能冻结搜索或正文。旧票不能继续预约，另行批准的有效报告冻结规则并停止剩余任务。另复跑六进程搜索修复演练。
- 后端 10 文件 124 项、桌面 8 文件 273 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。仅调整 `worker.test.tsx` 中自定义站点的模拟响应与预期次数，未运行含小红书的混合测试文件。未访问真实网站或账户，未重新打包。

### 动态搜索列表

[桌面读取器测试](../../apps/desktop/src/plugins/operations/search-lesson-reader.test.ts)覆盖原链接连续变化、整块主区域替换、延迟出现的列表、持续更新、页面无响应和取消。等待阶段只判断页面是否仍在更新，观察链接前重新取得许可。结果区需连续 400 毫秒未检测到相关结构、文字或属性变化。单次等待受 2.6 秒预算和当前许可限制。持续无法识别的页面仍按原有规则检查布局。

[离线 Chrome 演练](../../evals/operations_platforms/search.mjs)用十三个合成站点检查没有加载标记的换词和空结果。连续更换两次链接后，旧链接和中间链接均不应被读取。若站点保持旧列表不动超过观察窗口才开始更新，仍可能误判。受控案例不能覆盖所有动态站点。

**按可见标题识别分区**　仅在开发分支源码验证。两个新增站点复用同一对分区，交换推荐与搜索标题后仅更新文字节点。中英文标题分别带全角和半角括号数量，试跑只取当前分区的结果。撤权后未读取列表。结果区消失时冻结，重新示范和两次试跑通过后才恢复。标题重复、隐藏、与无障碍名称矛盾和分区嵌套由桌面测试覆盖。第七组[正文联测](../../evals/operations_platforms/article.mjs)使用日文标题，推荐文章未取得教学许可，区内文章完成两次试跑并确认入库。未验证真实站点或此前构建的安装包。

**用户选择分类**　[第九站](../../evals/operations_platforms/search.mjs)用两种方式识别同一结果页，用户选择帖子后，文章换序不影响结果，帖子为空时未借用文章。第八组[正文演练](../../evals/operations_platforms/article.mjs)验证选择日文笔记后拒绝其他分类里的文章链接。[窗口测试](../../apps/desktop/src/plugins/operations/worker.test.tsx)覆盖手动识别、探索后取消、取消响应丢失、切页、确认前复核、试跑和删除。候选仅支持已标出结果区的直接子分区及固定标题，未识别任意标签页、无限滚动或登录后内容。[包内复测](#v040-栏目教学与手机文章预览)覆盖合成网站和本地私有接口。真实平台仍待验证。

**搜索中切换页面**　[页面切换测试](../../apps/desktop/src/plugins/operations/search-lesson-sections.test.tsx)在识别完成与选项显示之间触发整页或页内导航，旧分类、待核对的搜索表单均失效。替换窗口后，旧窗口的事件不会清除新选择。[窗口测试](../../apps/desktop/src/plugins/operations/worker.test.tsx)在等待搜索回执时触发同网址导航，旧的「打开结果」按钮不再出现。仍可手动进入已核对编号的文章，另行确认预览。

**公开栏目入口**　[栏目表单测试](../../apps/desktop/src/plugins/operations/search-discovery.test.ts)验证站内目录、相对地址、隐式表单、重复目标、隐藏字段与跨站拒绝。第十、十一站在 Chrome 中分别使用日语社区帖子和指南目录。首页探索和手动搜索识别到同一完整路径。等待许可时将目标换成登录页，两站均零新增请求、零新增结果读取，原验证进度保持不变。确认前临时增加隐藏字段也阻止保存。[窗口用例](../../apps/desktop/src/plugins/operations/worker.test.tsx)另测正常确认、试跑和删除。仅覆盖明确的公开目录和同站单参数搜索，未验证真实平台、登录或需要脚本交互的搜索。

**首页搜索**　开发分支新增两个合成网站，分别使用 `/?s=词语`、`/ja/?s=词语`。离线 Chrome 在同一路径对照入口探索与人工示范。普通推荐列表不产生候选，隐藏字段和等待许可时更换搜索地址均阻止继续。改版后重新示范并换词验证。原先的 11 个站点同时通过。旧安装包不含此能力，真实网站登录和写操作未验收。

### 试跑反馈与今日安排

十三站都完成四次常规试跑，首站另做一次持续加载超时测试，两个栏目站点和两个首页搜索站点各增加一次入口变更拦截。首次成功后，第二次只换推广链接，第三次网页明确显示没有结果，进度仍为 1/2。第四次获得不同作品后通过。改版后从[历史版本](../../evals/operations_platforms/search.mjs)读回四次常规试跑，两次成功、两次失败。失败中重复和无结果各计一次。验证后另有一次成功的空搜索。

[接口回归](../../tests/plugins/test_operations_search_lessons.py)确认颠倒编号顺序仍算重复，迟到回执、取消清理和伪造原因不能重复记数。[今日安排](../../tests/plugins/test_operations_plan_limits.py)只显示按主题汇总的原因及换词建议，重复相同原因不会刷新计划，成功后提示消失。改排生成期间出现新的试跑问题时，原计划保留。旧版没有原因的失败仍只计入失败总数。以上为源码与离线 Chrome 的结果，未在 `9441363579` 包中提供。

## 任务回执与模型消耗

[长文修订对照](../../evals/operations_platforms/organization_pair.py)用相同临时配置和九段样本交替核对 `d42adec6dd` 与开发版。两版均完成 8 个样本，分类、摘要、事实和引用一致。初次整理、全文修改及标题变化各 4 次请求不变，单批局部修改从 4 次降至 2 次，两批修改从 4 次降至 3 次。[跨天复用测试](../../tests/plugins/test_operations_organization_lineage.py)中，正文未改动当天两版都没有调用，再次局部修改从 4 次降至 2 次。合计从 28 次降至 21 次，输入消息从 379,325 字符降至 252,835 字符。[断点与授权测试](../../tests/plugins/test_operations_organization_revisions.py)另覆盖缺段重试、撤权和最终提交时旧资料被移除。此对照未接入实际模型计量或账单，仅能说明这些样本上的请求变化。

[分批边界对照](../../evals/operations_platforms/organization_batch_pair.py)对同一手册的 13 个版本逐段检查整理字段、最终汇总请求、摘要和写作依据。两组对照都完成 13 个版本，分类和引用一致。与本轮起点 `4c83ddd2b9` 相比，请求 55 → 42 次，输入 924,047 → 590,641 字符。与此前未按整批复用的 `d42adec6dd` 相比，请求 72 → 42 次，输入 1,302,567 → 590,641 字符。改标题、插入前言造成全文移位和全面重写时没有跨版本复用。使用本地固定输出规则，未验证真实服务商的生成质量、Token 计量或收费。

[分段回归](../../tests/plugins/test_operations_organization_batches.py)覆盖容量变化、追加、重试重组、预算用尽后续做、错误的分组和检查点被修改。[跨版本演练](../../evals/operations_platforms/organization_batch_rollback.py)交替加载含分组与不含分组的两版插件，检查原文、旧整理结果、分段和写作依据。

[整理回退演练](../../evals/operations_platforms/organization_rollback.py)交替启动两个版本的源插件。七天合成样本的请求次数依次为 4、4、2、0、2、4、4。旧版整篇复用不打断新版的分段复用，旧版新写入的分段缺少请求依据，升级后首次修订会重新整理。每步回读此前的分段、分类和写作引用，核对没有生成平台动作或许可。该演练未安装桌面包，未累计长测时长。

[来源范围测试](../../tests/plugins/test_operations_organization_lineage.py)覆盖同批混入其他调试资料、私有原文和已撤回条目。仅整理可用资料。补读期间撤回当前来源会跳过其配图，撤回下一条则不再读取该网址。写入首个检查点和最终分类时撤回，均回滚当次写入。

[产出验证](../../tests/plugins/test_operations_run_outputs.py)区分任务结束、成稿检查和自动审核。核对复用、正文与图片评分、生产输入变化、审核规则调整和后续编辑。后台实际执行[采集到日报](../../tests/plugins/test_operations_turn_receipts.py)并核对各阶段数量，另在[整日流程](../../tests/plugins/test_operations_workflow.py)复核同文第二次执行沿用原稿。缺失记录不补猜，发生接管中断的已结算请求按原任务核对。

[回退演练](../../evals/operations_platforms/receipt_rollback.py)使用独立解释器交替加载 `38ee2beb09` 和开发版插件。旧版能读取原消耗，升级后不从可编辑的旧稿件推断历史审核结果。使用旧版修改稿件后再次升级，原对照记录保持一致。合成用量和评分只用于验证计算和保护条件。

[批次比较](../../tests/plugins/test_operations_run_comparison.py)覆盖业务、主题和阶段隔离，按执行方式区分批次，重试、恢复、跳过、未结束、费用缺失、换模型、不同币种和输出错误处理。[桌面测试](../../apps/desktop/src/plugins/operations/run-comparison.test.tsx)验证按需请求、翻页、选取对照、返回历史、错批次和迟到响应。费用和用量来自隔离测试数据，未核对真实账单或认定优化幅度。

[专用会话验证](../../tests/plugins/test_operations_turn_receipts.py)使用隔离目录、真实 Agent 会话和本地模型传输，按同一批次运行采集、整理、选题、写作和日报。第一次提纲可解析但字段不合规，第二次修正与正文沿用同一会话，历史前缀保持一致。重复提交相同批次未增加调用。另测决策只剩一次请求时的工具限制、拒绝稿外原文、单轮调用、响应解析失败和诊断丢失。场景不包含真实模型账单或平台提交。

[决策中断](../../tests/plugins/test_operations_decision_interrupt.py)在调用工具前后、追加请求前和最终答复返回时核对本轮依据。使用[新旧插件对照](../../evals/operations_platforms/decision_pair.py)复用相同的隔离资料和待办，基线为 `95b6991ddc`。首轮改目标时模型请求从 2 次降为 1 次，第二轮撤回偏好时从 3 次降为 2 次。两组都保留原任务。有效计划两版都用 3 次请求完成相同调整。核对了消息前缀、工具集合、状态、版本和各轮调用次数。每次返回的 30 Token 是本地测试输入，不能推算实际费用或生产质量。

[后台和接口验证](../../tests/plugins/test_operations_run_receipts.py)覆盖同批次部分失败、重试、恢复、跨天图片、重复回执、跨批次归属冲突、计费未确认、已确认零值、跨版本隔离及主题和配置不匹配。[桌面验证](../../apps/desktop/src/plugins/operations/run-receipts.test.tsx)覆盖主动读取、旧服务、切换主题、迟到响应、错误重试及按币种展示。仅使用临时业务和本地模型传输，未核对服务商账单。

## 多主题故障隔离和手动批次

[执行窗口轮询](../../tests/plugins/test_operations_heartbeat_isolation.py)在临时库中拒绝某一主题写入在线记录。分别让故障发生在另一主题领取前和领取后，验证可用主题只领取一次，故障主题恢复后仍取原命令。过期的日报缓存不再被其他窗口借用。原窗口已获一次发布许可时，故障不会解除占用或再发许可。[桌面验证](../../apps/desktop/src/plugins/operations/worker.test.tsx)覆盖故障提示、旧轮次过滤与恢复清除。

[数据库占用](../../tests/plugins/test_operations_poll_locks.py)通过私有接口验证。对八个主题中的七个交替持有写锁和独占锁，唯一可用主题分别排在首位和末位，保持锁定直到响应返回。核对其领取结果、繁忙名单、解锁后的队列与防重。共享目录写锁和归属库独占锁下，轮询须返回 503 和稍后重试提示，两条命令均保持排队。再验证同一工作线程轮询异常退出后，正常回执能等待更久并成功落库。[离线 Chrome 演练](../../evals/operations_platforms/worker-versions.mjs)另验窗口出现临时错误后恢复，账号检查和采集命令各完成一次。

[领取前后锁争用](../../tests/plugins/test_operations_poll_commit.py)在心跳成功后对候选主题持有写锁或独占锁，其他可用主题可领取，解锁后原任务仍在。开始领取后若响应需要的账号状态读取失败，命令、轮次、写入尝试和两层租约须一并回滚。领取提交后立即独占共享目录，原执行窗口仍应收到命令，提交许可只能领取一次。刷新失败后旧日报不能冒充本轮心跳。该验证不覆盖响应在网络传输途中丢失。

[调度回归](../../tests/plugins/test_operations_dispatch_isolation.py)在独立主题库拒绝认领和故障日志写入，另测无效时区和目录诊断保存失败。同一业务中另一主题仍能完成当日任务。恢复前遇到已有租约继续等待，恢复时间与原任务结果分别记录。旧轮次的错误不会带到新业务。模拟一条评论已获提交许可但没有回执，恢复后只出现只读核对命令，保留一份许可和一次扣次。离线测试未向平台发送评论。

[跨天锁争用](../../tests/plugins/test_operations_dispatch_contention.py)在五个主题中同时锁住四个，余下主题须在未解锁时完成补报。汇总仍显示可用主题，数据库繁忙时保留待领取的手动请求。任务已执行后持有写锁 1.5 秒，原回执仍能落盘、释放执行权，未创建重复批次。[重启及回退演练](../../evals/operations_platforms/overnight_dispatch.py)验证旧版本遗留的已发放提交许可的评论在新版只核对，旧版收到迟到回执后仍归入原日，次日登录不明只暂停新任务。时钟模拟不计入连续长测。

手动批次在收尾时遇到另一次调度，原请求保持执行中直至写入结果。快速首轮先执行时，另一请求仍在排队。执行权到期后，下轮按原批次对账。[业务汇总](../../apps/desktop/src/plugins/operations/workspace.test.tsx)区分同名主题，主题库无法打开时仍可查看已保存的故障，刷新不会发起手动任务。

## 跨日补报和工作流依赖

[日结回归](../../tests/plugins/test_operations_daily_close.py)使用临时业务和独立主题账本，验证一个主题在生成前中断，另一个在保存后失去回执。下一经营日只补前者，后者按原运行编号核对。每个主题各有一份正式报告、一份配套详情和一条本地提醒。没有新增网页命令或外部动作。模拟写入失败时，详情与摘要一起回滚。旧版孤立详情保留，后续报告引用本次实际生成的详情。

[进程退出演练](../../evals/operations_platforms/daily-close-recovery.py)使用真实临时 SQLite 库，在提交前和提交后分别退出一个工作进程。等待租约到期，两次独立进程重新调度。UTC 与上海两个主题按各自运营日期恢复，补生成一次，核对原快照一次，外部动作和模型调用均为零。

[桌面测试](../../apps/desktop/src/plugins/operations/workspace.test.tsx)从业务汇总跳转到原主题，尚无报告时可查看缺报原因。规则变更、重复申请、跨主题申请和额外动作参数均由后台重新核对。保存前接管、人工取消、预算限制、整套计划重跑和前一日流程阻塞另有覆盖。此处验证的是隔离测试中的跨日调度，候选包仍须实际连续运行 168 小时。

## 跨周经营判断与撤回

[私有接口与会话测试](../../tests/plugins/test_operations_weekly_decisions.py)覆盖八条依据、不可用读数、原作归属、过期版本、并发撤回、事务中断、跨主题隔离、已确认任务和正在生成的决策。撤回后不会改用更早一周的建议。[桌面测试](../../apps/desktop/src/plugins/operations/weekly-decisions.test.tsx)验证确认、取消、读取出处以及撤回回执丢失时只核对原判断。[离线交叉演练](../../evals/operations_platforms/weekly_decisions_rollback.py)检查 v0.3.0 的决策输入在撤回前有相应建议，撤回后只保留停用记录。再升级后可回看原读数，新的决策请求不携带旧判断。

## 跨周补录与历史口径

[后端回归](../../tests/plugins/test_operations_measurement_history.py)验证周日原作在下一周仍能补录、跨年查找、两个时区分别跨周、停用后不再回退旧口径、账号退出隐藏详情和同稿不同动作防混用。覆盖同一时刻冲突、零值、较早读数和未来日期。插入 5,000 条无关读数后再核对结果和 SQLite 虚拟机执行步数。步数只反映本地查询工作量。

[桌面回归](../../apps/desktop/src/plugins/operations/weekly-measurements.test.tsx)验证跨周标记、原发布记录跳转、历史日期查看和仅沿用口径。[五进程演练](../../evals/operations_platforms/measurement_history_rollback.py)验证旧版补录的零值可以刷新新版清单，重启后不会重复登记或改动本周目标。

## 采样来源、同刻冲突和补充读数

[私有接口](../../tests/plugins/test_operations_measurement_evidence.py)验证带时区的等价时刻、缺失和零值、无时刻的入库顺序、早于发布许可、其他作品和账号隔离。检查跨日新导入会让翻页和正在确认的补录失效，较新采样生效后旧冲突仍可逐项核对。[桌面测试](../../apps/desktop/src/plugins/operations/measurement-evidence.test.tsx)涵盖周复盘和原发布记录两个入口、只读历史日期、旧后台及回执丢失。

[跨版本演练](../../evals/operations_platforms/README.md#采样明细和冲突补录)使用原版和开发版交替写入同一临时业务。验证旧确认失效、补录后丢弃响应、旧版可读新值、重启只核对原结果、迁移保留全部读数且不恢复发布权限。未从实际账号采样。

## 按主题批量登记每周经营指标

[私有接口和事务测试](../../tests/plugins/test_operations_measurement_batch.py)覆盖跨主题、账号变化、跨周补录、零值、同一时刻冲突、预览后追加采样、并发确认及第二条入库失败。19 篇作品同日、同口径的原读数只查询一次。[桌面流程](../../apps/desktop/src/plugins/operations/measurement-batch.test.tsx)核实空行跳过、日期覆盖范围、统一预览、丢失回执只核对、异常预览拦截、旧后台和历史日期只读。

[新旧版本演练与对照](../../evals/operations_platforms/README.md#按发布周批量登记读数)检查旧版插入数据后不能沿用旧预览、重启核对、迁移保留原读数却不能重用旧确认。20 篇合成作品的单篇与批量流程比较了实际入库内容和复盘结果。业务转化与真实账号数据未验。

## 本周经营指标复盘

[接口与决策回归](../../tests/plugins/test_operations_weekly_measurements.py)核对自然周跨年、开始日期、登录失效、不同主题、口径差异、冲突、未知与零值。真实决策会话使用离线模型传输，验证同口径读数能进入有限输入。[桌面回归](../../apps/desktop/src/plugins/operations/weekly-measurements.test.tsx)核对配置、按主题打开原发布记录和只带入统计口径。[六进程演练](../../evals/operations_platforms/weekly_measurements_rollback.py)验证旧版补录可刷新新版清单，停用后回退与再升级都保留读数。未验证实际转化。

## 原发布记录补录与跨日观察

[后端回归](../../tests/plugins/test_operations_publication_measurements.py)覆盖私有接口、已验证账号与原稿、登录代次、同一作品的冲突归属、并发重复、回执恢复、跨午夜许可、夏令时歧义、同日旧值补录、周判断停用和事务失败回滚。网页计数与经营读数分开。备份恢复后读数保留，不带入原账号的执行权限。[桌面回归](../../apps/desktop/src/plugins/operations/publication-measurements.test.tsx)核对原记录入口、沿用口径、零值、时区、断线只查和冲突提示。[五进程演练](../../evals/operations_platforms/publication_measurements_rollback.py)验证新登记可由旧版读取，再升级后仍能核对丢失的回执且不会重复登记。

## 已发布作品与下次选题

[后端回归](../../tests/plugins/test_operations_topic_feedback.py)覆盖私有接口、账号与主题隔离、原稿变化、相同操作重放和跨窗口冲突。通过本地传输验证实际选题会话的请求和工具访问。反馈撤回会中止在途调用，保存前撤回也会阻止写入，模型不可用时不恢复已停用候选。已指定题目和历史产出数不变。公开读数按平台、账号、原稿、可核对的作品编号和统计口径筛选，缺失和冲突不冒充零值。

[桌面测试](../../apps/desktop/src/plugins/operations/topics-panel.test.tsx)核对反馈展示、冲突后刷新与撤回。[五进程回退](../../evals/operations_platforms/topic_feedback_rollback.py)由旧版队列和离线回执建立原作。新版读数及反馈进入本地复核，连续选题两次只有一次模型请求。旧版回读、再升级后均不能自动采用已撤回推荐，仍可读取用户选定的题目。演练没有测量真实转化。

## 日报经验和补录

[临时业务回归](../../tests/plugins/test_operations_daily_experience.py)核对重复导入、跨时区的同一时刻、不同主题下的相同编号、人工批次和旧版经验。较早的采样、不同账号和私有数据不替换原经验。补录改变可比样本后，原日报可查，旧经验和缓存的经营策略停止参与计划。再次补录后，前次预览不能提交。原任务与权限保持不变。

[旧版补录后的恢复](../../tests/plugins/test_operations_metric_recovery.py)核对同一批重复补录、不同主题同编号、并发打开、事务中断重试，以及连续三期中各期更正对改排和周判断的影响。[新旧插件交替演练](../../evals/operations_platforms/metric_rollback.py)用三个临时资料库验证初次升级、人工核对、回退、重复导入、再次补录和重启。第二个库只有经营重点缓存，没有日报经验。第三个库在首次升级前已删除经验，回退后即使改动排名再出报也不重新创建。[并发重报测试](../../tests/plugins/test_operations_daily_reimport.py)核对已采纳、已失效、已删除和人工编辑的决定，不同主题、日期、平台、账号和统计口径各自可以学习。另验业务备份恢复后，既有的两条同口径历史分别保留，重报不新增第三条。已删除的决定能从原日报核对时，恢复后仍不重新学习。两次升级均不恢复旧建议，原日报和规则保留。只覆盖本地源插件，未安装历史桌面包。

[桌面核对](../../apps/desktop/src/plugins/operations/metric-windows.test.tsx)覆盖零值、冲突后样本不足和明确接受新比较。接受后回到观察中，须另行采纳。未验证真实平台转化或付费模型效果。

## 单日经验试验

[分配与撤回测试](../../tests/plugins/test_operations_trial_assignment.py)覆盖人工修改、批准、撤销调整、未分配、同日重复请求、已启动和分配后再编辑。只有未开始且仍是原版本的任务允许恢复原说明，取消不调整任务指令、权限或额度。历史继续保留。[经验卡片](../../apps/desktop/src/plugins/operations/metric-windows.test.tsx)区分等待、已关联和不可撤回状态。

## 主动评论候选防重

[候选测试](../../tests/plugins/test_operations_comment_candidates.py)覆盖同一笔记多次出现、模型拒绝、同账号跨主题和账号位置、恢复后的历史目标、生成提案期间被其他位置占用。重复目标不占详情和模型次数，独立候选仍能继续。账号额度不足仍停止。已办结目标仅在本主题的新人工请求中允许重新检查。测试使用临时业务和本地模拟网页，不向平台提交。

[桌面回归](../../apps/desktop/src/plugins/operations/debug/action-blocker.test.tsx)核对调试批次与事件的业务和主题一致时才可跳转，旧记录、异常编号和其他主题均不提供原评论链接。

[页面检查](../../apps/desktop/src/plugins/operations/comment-dom.test.ts)覆盖第 11 条评论与长度超过 300 个字符的同文评论。可见全文仅在当前页面比较，模型输入仍按原上限截取。[回执核对](../../tests/plugins/test_operations_comment_receipts.py)在原命令已见匹配旧编号时拒绝用无编号文字判成功。重启、迟到回执和原页面记录丢失均以原许可为界。有效新编号能结清原动作，清除当前待核对提示，不再发送。

## 自定义网站训练

[网页候选回归](../../tests/plugins/test_operations_training_web_candidates.py)验证确认、撤回、旧预览失效、撤权、页面冻结、同文不同版本、真实临时库迁移和回执丢失。只有被选择的训练版本拥有填写回执。同文候选仍受防重约束。旧客户端不接收训练候选，独立恢复的业务只保留防重记录。

[Chrome 演练](../../evals/operations_platforms/draft-lesson.mjs)以手工录入的合成样稿，在训练面板和网页助手之间两次列入候选、中间撤回。未选定时网页列表为空。独立确认后只填写一次，回到训练室可查原读回状态及后续署名不一致的观察记录。没有生成正式稿件、发布动作或真实网络提交。

[账号与版式测试](../../tests/plugins/test_operations_training_sites.py)覆盖切换账号再切回、同账号重复检查、登录过期、未知、退出、验证页、昵称摘要、移除站点、旧版样本和生成时冻结。训练目标中不含页面地址、账号、平台编号或路径摘要。独立的标题和正文限制仅在两次验证一致时可用。

[离线 Chrome 演练](../../evals/operations_platforms/draft-lesson.mjs)分别加载固定路径与自定义路径、原生文本框与纯文本编辑区。核对第一份样本后训练室仍显示未知，第二份验证完成才使用一致的输入框上限。未验证真实平台采用的字符计数和模型生成质量。

## 选题依据与独立试写

[闭环验证](../../tests/plugins/test_operations_agent_journey.py)从专用采集会话开始，实际经过整理、选题、手选创作卡、轻量写稿、成稿核对和人工排期。网页和模型均使用离线响应。核对未完成时不允许作为作品反馈，核对通过后仅记录一次相同指标，用户指定的反馈方向回到下一批选题。验证过程及限制见[回执演练](../../evals/operations_platforms/README.md#采集选题创作和发布核验)。

[二期工具](../../evals/operations_creation/pilot-v2.md)分开保存候选标注、同图同文标题盲选及同条件写稿对照。测试覆盖缺题、改序、输入漂移、超时、双拒、费用未知、失败回执和严重误放。离线浏览器演练只验证交互和文件往返。实际筛选准确率、标题偏好和新稿采用率均须另用本人选择和真实回执核对。

[改稿与采用回归](../../tests/plugins/test_operations_writing_outcomes.py)核对同篇多次手改、撤回、只换图、人工采用与核实发布并存、暂停参考与恢复、旧版稿件和登录变化。检查推荐请求不重复统计同一作品，稿件、授权或本人反馈失效后不采纳过期结果。[跨版本演练](../../evals/operations_platforms/README.md#改稿与采用记录)确认明确采纳后才更新偏好，不代替本人盲评。

[单篇不发与恢复](../../tests/plugins/test_operations_creative_decisions.py)验证请求重放、迟到确认、账号切换后再切回、已排期、分发结果不明、素材撤权、旧快照和备份恢复。[界面测试](../../apps/desktop/src/plugins/operations/creative-decision.test.tsx)覆盖取消、确认、原请求重试和从待审核页恢复。[旧版回读](../../evals/operations_platforms/README.md#暂不发与恢复)检查暂不发稿件不能被旧版误选。

[标题对照](../../apps/desktop/src/plugins/operations/creative-preview.test.tsx)使用同一图片节点和配文验证双预览、标题改写、图片顺序、撤回及切换稿件。[服务端回归](../../tests/plugins/test_operations_creative_preview.py)核对公开标题与作品名、授权中断、排期失效、旧请求和不支持的标题模式。[四进程演练](../../evals/operations_platforms/README.md#公开标题与局部修改)检查旧版读到的仍是公开标题。未在真实平台尝试无标题发布，二期六组盲选需本人另行完成。

[选题价值判断](../../tests/plugins/test_operations_topic_value.py)检查评分不能覆盖证据缺口或未知判断，同一角度换标题不会占第二个每日名额，重新锁定要复查来源和实拍。相同材料下保留待判断题，明确要求重新生成时才再次请求。[旧版与新版交替回读](../../evals/operations_platforms/README.md#分享判断与手动恢复)检查人工选择与权限边界。这些是合成回归，二期用户独立标注的 12 个候选仍待实测。

[正式写稿恢复](../../tests/plugins/test_operations_creative_recovery.py)覆盖长文提纲、范文撤回、重选、超长压缩、手改、格式重试、封面制作和人工批准后的迟到写入。验证有效输入恢复原稿并按同一张卡修订，失效输入不再触发后续调用。[交替回读](../../evals/operations_platforms/README.md#正式写稿中断与回退)核对重启后沿用提纲和正文，保留旧版手改。

[正式稿纠错](../../tests/plugins/test_operations_creative_release.py)从带卡练习送审开始，检查富文本预览、重复提交、另存副本、直接编辑、更新来源、授权中断、人工审核和跨站分发。检查错误内容能留在编辑阶段，改正后仍经人工审核。测试只生成隔离库中的审核记录，不执行外部发布。

[首轮十题回归](../../tests/evals/test_operations_creation_regression.py)读取原题，逐题对照符合观察的文案与一处无依据或复刻的文案，分别通过模型结果复核和送审前本地检查。该项不评文风，不生成用户评分。

[创作卡回归](../../tests/plugins/test_operations_creative_training.py)覆盖缺实拍、抽走卡片凭据、跨平台、重选、重写、手改虚构频次、换图、撤权后再授权、范文失效及重复送审。用合成素材和本地模型响应检查同行正文没有进入事实资料。[五进程演练](../../evals/operations_platforms/creative_training_rollback.py)交替加载新旧插件，验证旧版看不到受约束练习、升级后原练习与普通稿共存、送审保留原卡及人工复核、迁移不带私有训练和许可。

[接口与训练回归](../../tests/plugins/test_operations_topic_training.py)通过隔离的选题 Agent 会话和本地模型响应核对从公开资料、整理、候选预览到训练与独立送审。覆盖最近 100 条外的资料、11 条引用时显式选材、来源改文、换主题、换批、撤回反馈、分析权限变化和旧候选兼容。检查没有替换正式选题、写入长期素材或建立发布排期。

[桌面联动](../../apps/desktop/src/plugins/operations/topic-training.test.tsx)检查平台间临时输入隔离、取消、换主题、旧后台降级、缺失原文和失败后手动重新试写。[六进程演练](../../evals/operations_platforms/README.md#从候选选题进入训练室)验证旧版拒用新交接、升级试写、回执重放、撤回后原练习可读和业务备份隔离。未验证付费模型生成质量。

### 普通改稿分项取样与副本去重

2027 年 1 月 2 日，基线 `5a3b72d521`，实现 `0e608bc68e`。基线将一份改稿的四份副本当成四篇，从而产生了没有独立依据的偏好建议。先取八篇再看改动部位，也会使近期只改标题的稿件挤掉正文依据。现在在所选场景的最近 30 份候选中，标题和正文各取最近 8 篇符合条件的稿件。比较同场景的完整原稿和当前稿标题、正文，副本对每项只计一次。参考开关仍由各篇独立控制。

- [后端专项](../../tests/plugins/test_operations_edit_sampling.py)共 9 项。覆盖相同副本、不同场景和改后正文、两项独立计数、参考范围撤回、忽略决定与新证据。模型输入按实际入选部分合并，只提供统计及场景，不带稿件原文、标题或分组标识。
- [桌面专项](../../apps/desktop/src/plugins/operations/edit-sampling.test.tsx)区分允许参考的份数与实际统计篇数，说明重复及超出最近八篇的部分，旧版无取样信息时沿用原显示。
- [六进程回读](../../evals/operations_platforms/edit_sampling_rollback.py)复现旧版按四份记录忽略的建议在合并为三篇后重现。修复后，相同依据仍保持忽略，旧版单独修改副本后按新稿计数，改回后重新合并，用户取消忽略时按最新证据重算。另复跑[单项撤销](../../evals/operations_platforms/edit_decisions_rollback.py)及[参考范围](../../evals/operations_platforms/edit_focus_rollback.py)。
- 后端 23 文件 270 项、桌面 15 文件 68 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。未生成安装包，未使用真实账号或真人盲评。小红书相关及混合测试继续暂停。

### 改稿建议的单项撤销与取消忽略

2027 年 1 月 2 日，基线 `baf02fd092`，实现 `7a0b8cb1da`。旧版将采纳和忽略都存为不再提示的标记，只有整版恢复。新版分别记录最近 30 条改稿建议决定。单项撤销使用现有偏好历史核对原值，只恢复采纳后未再变动的那一项。取消忽略只解除提示限制，是否再次出现由当前依据决定。旧标记没有决定类型，不推断或补建历史。

- [后端专项](../../tests/plugins/test_operations_edit_decisions.py)共 9 项。覆盖分项还原、同一项修改后改回、历史超限、原文恢复、保留避免用语、并发防重和主题平台隔离。复现并修复普通平台账号切走再切回后，旧页面仍能提交操作。偏好记录不复制稿件标题或原文。
- [桌面回归](../../apps/desktop/src/plugins/operations/edit-decisions.test.tsx)验证展示采纳前后值、二次确认、未保存修改保护和断线后不重复请求。
- [六进程回读](../../evals/operations_platforms/edit_decisions_rollback.py)覆盖旧版改稿、新版采纳和忽略、旧版手改口吻与说明、新版拒绝旧请求并单项撤销、回退与再升级。另复跑[参考范围回读](../../evals/operations_platforms/edit_focus_rollback.py)。原稿版本不变，无执行任务、许可或扣额。
- 后端 22 文件 261 项、桌面 14 文件 66 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅验证本机普通平台合成稿件，未做真实账号或真人盲评，未生成安装包。小红书及混合测试继续暂停。

### 从运营经验核对原作品

2027 年 1 月 2 日，基线 `5821ec1fbc`，实现 `65df9d6247`。基线复现了决定长期采用后原作品判断入口消失、试稿离开最近列表后难以撤回，以及旧版未确认试验仍显示为优先复用。现在由写稿时引用的经验版本证明原试验日期，复核主题、任务、执行记录和作品。长期偏好与单篇采用判断分别保留。

- [后端专项](../../tests/plugins/test_operations_trial_work.py)共 8 项。新增 31 篇其他样稿后仍可从经验查看原登记和最近 20 条采用记录，改选和撤回沿用原作品版本校验。覆盖长期采用、继续观察、删除、切换账号、争议、无关事件、同业务跨主题与其他业务隔离。未确认的旧比较只降级展示，不覆盖原历史。
- [桌面专项](../../apps/desktop/src/contrib/operations-trial-work.test.tsx)验证展开前不读链接、按原主题和登记版本撤回、判断变化后丢弃延迟返回的旧详情。未确认的试验不展示优先复用建议。
- [六进程回读](../../evals/operations_platforms/trial_work_rollback.py)核对旧版确认和长期采用、升级查回、回退改为继续观察、再升级拒绝旧详情并撤回，回退再升级后历史顺序和偏好不变。另复跑[七进程采用回读](../../evals/operations_platforms/trial_application_rollback.py)。
- 后端 21 文件 252 项、桌面 13 文件 63 项、12 项项目检查、TypeScript、改动文件 ESLint 与桌面构建通过。使用离线合成作品，未验证真实平台或真人采用率，未生成安装包。小红书相关和混合测试仍暂停。

### 试验改动的实际采用与撤回

2027 年 1 月 2 日，基线 `ef7d907302`，实现 `e9c6f71292`。原来只要普通样稿属于试验任务，即使没有作品登记或采用确认，提交相同稿件编号的指标也会产生比较。现在从执行记录、写稿时引用的经验版本、试验内容、原账号与作品登记核对来源。单独确认实际采用后，该作品的同口径读数才参与试验效果比较。确认仅表示运营人员对具体改动的判断，不授权外部动作，也不等于独立网页核验。

- [后端专项](../../tests/plugins/test_operations_trial_application.py)共 9 项，覆盖未采用、撤回、两期结论失效、账号切换、并发、写入失败回滚、原稿或引用变化、登记争议和打开页面后的状态刷新。历史版本保留，重新确认不会自动复用原结论。另在[调度回归](../../tests/plugins/test_operations_trial_routing.py)核对真实试稿流程和原作品标识。
- [桌面专项](../../apps/desktop/src/contrib/operations-trial-application.test.tsx)验证不预选、确认前不写入、断线重读、依据变化清空未保存选择，以及退出登录后仍可撤回。
- [七进程回读](../../evals/operations_platforms/trial_application_rollback.py)从旧版登记开始，验证升级不自动确认、旧版拒绝新操作、当前版确认防重、回退补录、再升级后拒绝过期请求与撤回后重开。复跑[分配回读](../../evals/operations_platforms/trial_routing_rollback.py)。旧版本身仍使用原复盘规则。
- 后端 20 文件 244 项、桌面 12 文件 61 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。使用本机合成稿件与离线数据，未操作真实账号、做用户盲评或验证安装包。小红书相关及混合测试继续暂停。

### 单日试验与任务平台匹配

2027 年 1 月 2 日，基线 `09ad4e1771`，实现 `9d1e6e24c0`。基线能把指定平台的经验安排给其他平台、未指定平台的选题或人工发布账号。现在分配时核对任务目标、试运营候选和登录身份。先为指定平台的试验找匹配任务，其他经验仍可使用余下任务。未找到匹配时保留等待，不改用户已经处理的安排。

- [后端专项](../../tests/plugins/test_operations_trial_routing.py)共 8 项。覆盖错平台、错账号、人工发布、多个待分配试验、一次性分配与撤回、重复试验保留原账号。通过本机调度执行普通样稿，核对经验确实进入写稿输入。用同一稿件在两个账号下的合成读数验证两期复盘只采纳原作者的数据。通用试验从第一期开始沿用已观察的平台。
- [桌面专项](../../apps/desktop/src/plugins/operations/trial-routing.test.tsx)验证等待提示、任务名称与平台、旧版错配警示，以及任务开始后不能撤回。
- [六进程回读](../../evals/operations_platforms/trial_routing_rollback.py)复现旧版分配到其他平台，升级仅提示，明确撤回后恢复原任务。新版分配到正确任务后，回退与再次升级均未重复安排。另复跑[账号与推荐回读](../../evals/operations_platforms/account_guidance_rollback.py)。旧版本身仍按原规则分配。
- 后端 19 文件 235 项、桌面 11 文件 59 项、项目 12 项检查、TypeScript、改动文件 ESLint 与桌面构建通过。小红书及混合测试继续暂停。仅用离线合成样本，不代表真人采用率或真实平台发布结果。

### 试验账号与复盘撤回

2027 年 1 月 2 日，基线 `f870de40af`，实现 `628f62f649`。基线复现了同平台其他账号的经验进入推荐、切回原账号后旧推荐仍可保存，以及普通试稿重复读取或绕过撤回，直接使用平台卡片结论。现在只将仍符合条件的复盘作为一条经验提供给普通试稿，按原账号筛选指标经验与跨期试验后再限制条数。

- [后端专项](../../tests/plugins/test_operations_account_guidance.py)共 16 项。切换账号、登录状态不明、验证中、退出和切回均检查引用。核对索引和未建索引的新记录、较多无关经验的排序、通用偏好保留、生成期间撤回和切换、人工发布不推断作者。待分配试验在账号切换时继续等待，人工修改的任务保持原样。
- [桌面回归](../../apps/desktop/src/plugins/operations/platform-review-updates.test.tsx)验证原决定保留、账号不匹配时可撤回、账号恢复后允许新试验。切换不改变历史记录。
- [七进程兼容演练](../../evals/operations_platforms/account_guidance_rollback.py)用旧版生成推荐，升级后拒绝未绑定账号连续性的旧推荐。回退期间切换账号再切回，新版均拒绝过期待采纳项，重新推荐后可保存。另复跑[五进程补录回读](../../evals/operations_platforms/platform_review_updates_rollback.py)。旧版本身不具备新增筛选能力。
- 后端 19 文件 234 项、桌面 10 文件 56 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。普通平台采用本地合成数据，未操作真实账号。小红书相关和混合测试继续暂停。尚未打包或做真人盲评。

### 平台复盘引用与补录

2027 年 1 月 2 日，基线 `af144980b6`，实现 `8332aff873`。普通试稿先复盘并采用建议，随后补录同日较晚读数，旧建议仍被用于写稿。另一用例复现了只收到部分指标的新复盘再次引用旧读数。现在保存前核对同日同口径的完整记录，补录时分别检查当前平台结论和历次采用的经验。

- [后端专项](../../tests/plugins/test_operations_platform_review_updates.py)验证较晚读数、同刻冲突、同一外部作品的不同登记、其他账号和主题隔离、旧建议拒绝保存、历史经验独立停用、重复导入及中断回滚。保留原依据与人工决定，新复盘需另行采用。
- [桌面专项](../../apps/desktop/src/plugins/operations/platform-review-updates.test.tsx)验证暂停的「平台特点」显示原值、日期、账号、口径与观察时长，零值可见。用户可在平台研究核对登记，不再出现仅供日报经验使用的重算入口。
- [五进程回读](../../evals/operations_platforms/platform_review_updates_rollback.py)覆盖旧版已消费日报回执、首次升级、回退补录、再次升级和重复打开。首次升级检查已有引用，后续按独立待查记录复核。另复跑[读数更正回读](../../evals/operations_platforms/trial_corrections_rollback.py)。
- 后端 18 文件 218 项、桌面 10 文件 55 项、12 项项目检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅验证离线合成数据，未打包或访问真实平台。小红书相关及混合测试继续暂停。

### 普通试稿读数更正与判断停用

2027 年 1 月 2 日，基线 `ef4d6e8b8d`，实现 `db4919c2ec`。旧版只能登记新采样，不能单独更正同一次采样的误录数值。新增明确确认的更正入口。原编号保留在本机历史中，新的有效记录沿用原采样时间、日期、账号、作品、单位及统计口径。发现更正后已采用的平台经验仍能进入创作推荐，已补充对原复盘引用的检查。

- [后端专项](../../tests/plugins/test_operations_trial_corrections.py)共 13 项。误录值更正为零后仅计一条，旧日报原文保留，相关日报经验暂停、跨期试验和原周判断停用，旧创作推荐不能再采纳。再次更正到原值不会恢复已停用的决定。其他来源仍有冲突时不参与比较，较早读数更正不替代后续采样。并发只成功一次，回执写入失败时原记录完整回滚。
- [桌面回归](../../apps/desktop/src/contrib/operations-trial-corrections.test.tsx)验证新旧值对照、明确确认、版本变化后关闭旧对话框、保留更正历史、与待登记新读数隔离及断线时只读查询。
- [六进程回读](../../evals/operations_platforms/trial_corrections_rollback.py)验证旧版采样、新版准备、旧版拒绝更正请求、新版更正后丢失响应、旧版拒绝重复采样并补录较晚读数、再升级恢复回执与历史。另复跑[采样回读](../../evals/operations_platforms/trial_samples_rollback.py)。更正明细保留在本机，跨业务导出的指标只含生效值。
- 后端 17 文件 213 项、桌面 9 文件 54 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。使用合成稿件与离线输入，未验证真实平台或安装包。小红书及混合测试继续暂停。

### 普通试稿跨时区采样与回执

2027 年 1 月 2 日，基线 `b897b0e3b6`，实现 `88077e05e9`。旧表单把观察日期直接拼到本机时刻，跨时区时不能选择相邻的本机日期。新版保留主题观察日，可直接按主题时区录入，也可填写本机日期与时刻。服务端按明确时区校验，统一换算到 UTC 去重。只记日期不补造时间。

- [后端 29 项专项回归](../../tests/plugins/test_operations_trial_samples.py)覆盖相邻日换算、同刻去重、夏令时跳过和重叠、未来时间、原发布日期下界、时区变更、只记日期、零值和并发。回执与指标同一事务写入。原稿、指标或登记条目不匹配时不能认定为保存成功。差异记录在独立库恢复后保留采样时区、时刻和原始零值，本机回执不迁移。
- [桌面回归](../../apps/desktop/src/contrib/operations-trial-samples.test.tsx)覆盖切换时区清空旧时刻、按原观察时区显示、明确成功或拒绝及断线后仅核对一次。查询不再次携带指标内容。
- [六进程回读](../../evals/operations_platforms/trial_samples_rollback.py)验证旧插件拒绝新的跨时区请求、新版写入后丢失响应、旧版补录日期读数、再升级和重启。两种读数均保留，同一端同一时刻换时区重复录入被拒绝。另复跑[作品登记回退](../../evals/operations_platforms/trial_publication_rollback.py)。
- 后端 16 文件 200 项、桌面 8 文件 49 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅使用临时业务和本地输入，未在真实平台或安装包验证。日期校验提取为共用函数，小红书专用页面与混合测试继续暂停。

### 普通试稿跨天登记与断线确认

2027 年 1 月 2 日，基线 `cce22fa12a`，实现 `da12b89957`。旧版普通登记只记录填表日期，无法按实际发布日补录更早的指标。新版在桌面确认账号、日期和作品链接，保存实际发布日期与当时的主题时区。没有明确登记时区的旧回执仅展示登记日。

- [后端回归](../../tests/plugins/test_operations_trial_publication.py)覆盖已绑定账号和人工发布账号、跨天补登、主题时区变化、跨午夜确认失效、原稿和试运营决定变化、并发登记、同链接防重和发布当日指标。差异记录通过迁移模块导出、校验并在独立业务库恢复，保留实际日期和时区，未携带本机请求摘要。
- [桌面回归](../../apps/desktop/src/contrib/operations-trial-publication.test.tsx)检查信息变化后重新确认、旧日期标注、明确拒绝、正常成功和断线。响应不明时只发一次回执核对，核对不带作品链接和账号。未确认和冲突需要人工核对，不重新提交。
- [六进程演练](../../evals/operations_platforms/trial_publication_rollback.py)覆盖新版准备、旧版拒绝未知操作、新版登记后丢弃响应、旧版补录指标、新版恢复和重启。原日期、时区和指标保持一致，其他请求不能冒认成功。另复跑[样稿依据与历史登记](../../evals/operations_platforms/trial_basis_rollback.py)。
- 后端 15 文件 171 项、桌面 7 文件 41 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。仅在本地隔离业务和进程内 API 验证，未操作真实账号或验证安装包。小红书及混合测试仍暂停。

### 已保存试稿的依据核对

2027 年 1 月 2 日，基线 `47ad6c3286`，实现 `c1a49cd3bd`。普通平台新样稿与实际引用的资料、经验和跨期试验版本在同一事务写入。工作台按原稿、原业务和账号范围核对，只返回数量、需复核数和记录状态。历史样稿无记录时不从当前资料推断，跨业务导出不携带此记录。

- [后端回归](../../tests/plugins/test_operations_trial_basis.py)覆盖引用去重、模型未收到的资料不计入、换文再还原、经验过期和重新采用、跨期试验失效、样稿变化与旧稿无记录。模拟依据写入失败时样稿一并回滚，试稿机会保留。工作计划增量刷新能显示变化。已结束的账号试运营只读，原有条件允许的作品仍可登记和补录指标，重复登记被拒绝。
- [桌面回归](../../apps/desktop/src/plugins/operations/trial-basis.test.tsx)覆盖收起时可见的复核提醒、展开后的分类数量、资料变化后的登记与指标、缺少历史版本和旧后台兼容。提示不会创建外部操作或代替人工判断。
- [六进程回读](../../evals/operations_platforms/trial_basis_rollback.py)通过旧版创建试运营、新版保存样稿、旧版撤回经验并登记已有作品、新版补录指标、旧版替换资料再还原、新版重开。原稿、登记链接、账号及指标读取正常。另复跑[试稿入库与名额](../../evals/operations_platforms/trial_generation_rollback.py)。
- 后端 14 文件 159 项、桌面 6 文件 33 项、项目 12 项检查、TypeScript、改动文件 ESLint 与桌面构建通过。仅使用临时库、合成记录与离线响应，未验证真实外发或安装包。小红书和混合测试仍暂停，手机端冻结。

### 普通平台试运营样稿写入复核

2027 年 1 月 2 日，基线 `e31ac0551e`，实现 `f523d57fec`。基线复现生成期间停用试运营、换文、改回旧文、改写偏好和切换账号后仍保存旧结果，最新登录状态不明时仍用上次已登录的记录开始生成，以及两份并发结果都报告保存成功。已将写入复核放在同一 SQLite 写事务里，模型调用期间不持有写锁。

- [试稿回归](../../tests/plugins/test_operations_trial_generation.py)共 25 项。两路生成分别覆盖同一候选和同主题不同候选，只有一份结果能占用试稿名额。账号切换再切回、接管后释放、跨天、执行中断、业务切换和人工保留常规稿时停止保存。正常刷新相同身份不误拦。另验证计划任务只采用匹配平台和账号的跨期试验。
- 使用本地替代的模型传输验证实际输入。响应期间撤回已采用经验后未保存样稿，临时库保留一次调用、额度及合成用量与费用记录。并发验证针对入库，不保证两次已开始的模型请求可以合并或退费。
- [六进程演练](../../evals/operations_platforms/trial_generation_rollback.py)覆盖旧版建立试运营、新版写稿时撤回依据、旧版重新研读、新版调度入库、回退与再升级。已存样稿和任务归属一致，两个版本都不重复领取或再生成。另复跑[资料换版回读](../../evals/operations_platforms/platform_editions_rollback.py)。
- 后端 13 文件 150 项、桌面 5 文件 27 项、项目 12 项检查、TypeScript 和桌面构建通过。未调用付费服务、访问真实平台或发布。本次没有验证小红书专用图文流程、真实登录及安装包，混合套件继续暂停。

### 平台研读资料换版与撤回

2027 年 1 月 2 日，基线 `5022ab7cb1`，实现 `8255a1aa67`。在临时业务中复现同一编号和网址更换正文后，旧研究结论仍被重新推荐，模型返回前资料撤回、换文或改回原文时仍能写入。另复现工作计划带上次快照刷新时误报没有变化。

- [资料版本回归](../../tests/plugins/test_operations_platform_editions.py)覆盖新旧观察、资料换版、回收、换文再改回、主题目标变化、补总结前复核及补总结期间撤回。未改变正文的新增检索词不使结论失效。新推荐及普通试运营样稿不使用失效的研究内容。
- 工作计划增量读取与账号页 API 仅返回有效观察。单条失效时保留其他观察，候选决定不变。[桌面回归](../../apps/desktop/src/contrib/operations-platform-research.test.tsx)确认卡片提示失效，刷新不触发研读或入驻，点击「继续研究」才提交研究请求。
- [六进程回读](../../evals/operations_platforms/platform_editions_rollback.py)验证旧库升级保留未变的观察、回退后替换正文、再升级隐藏旧总结、重新研读恢复，以及旧版换文再还原后仍须复核。另复跑[运营经验回读](../../evals/operations_platforms/advice_evidence_rollback.py)。首次升级前未记录的正文变化不能追溯，旧插件自身不检查新版标记。
- 后端 8 文件 68 项、桌面 5 文件 27 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。采用本地资料和固定模型响应。未进行真实平台、付费模型、安装包或本人盲评验收。小红书和混合测试仍暂停。

### 运营经验撤回与推荐失效

2027 年 1 月 2 日，基线 `3f676a3ff5`，实现 `fcf55fb197`。在隔离业务中复现 7 项失败，包括经验改为观察、过期、删除、撤回再采用同文、推荐生成中撤回、资料移入回收站和本账号试验失效。修复后，生成前后、沿用采纳项试写和提交保存时核对本次引用的依据。用户已保存的偏好不会被追溯改写。

- [依据回归](../../tests/plugins/test_operations_advice_evidence.py)覆盖主题时区跨日、原地址下正文替换、其他主题和账号隔离、重复文本、同一事务内撤回与回滚。未重建索引时检索结果与重建后相符，核对不会提交调用方事务。业务内缺少推荐版本时停止沿用，手动修改仍可单独保存。
- [桌面回归](../../apps/desktop/src/plugins/operations/preference-adoption.test.tsx)验证采纳时的依据数量、冲突后清除旧提案与试写、撤销全部采纳保留其他手写项。版本冲突不会自动重试。
- [六进程演练](../../evals/operations_platforms/advice_evidence_rollback.py)验证升级拒绝旧提案、回退后撤回并重新采用相同经验、新版拒绝过期试写及保存、仅重建索引后有效推荐仍可保存一次。另复跑[场景切换和历史恢复](../../evals/operations_platforms/preference_adoption_rollback.py)。两个流程均使用隔离库与进程内 API，检查没有新增外发命令、写入许可或扣额。
- 后端 7 文件 58 项、桌面 4 文件 21 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅验证本地流程，模型使用固定返回，不计入二期盲评。小红书及混合测试继续暂停。未验证真实账号、付费服务或安装包。

### 创作偏好分项采纳与场景复核

2027 年 1 月 2 日，基线 `dbc822707f`，实现 `49a7baf3df`。基线复现手动修改使已采纳项目丢失推荐标记、只查看推荐被记为采纳、选择新场景仍使用原场景的改稿，以及生成中改回原文后过期提案仍返回。新版区分待采纳提案、已采纳但未保存的单项与手动修改。

- [后端](../../tests/plugins/test_operations_preference_adoption.py)验证未保存的场景切换、评分和写法反馈筛选、生成与试写中撤回、保存前缺失依据、变更场景、字段校验及历史恢复。当前场景的改稿证据变化时停止沿用原推荐，手动保存仍可用。
- [桌面](../../apps/desktop/src/plugins/operations/preference-adoption.test.tsx)验证无改稿时显式传空值、逐项采纳、单项撤销还原手写草稿、继续编辑、切换场景、试写、再次推荐、仅查看不计入采纳和全部撤销。已采纳的文本继续编辑时保留来源，撤销恢复这一项采纳前的值。
- [六进程演练](../../evals/operations_platforms/preference_adoption_rollback.py)使用同一隔离库切换插件版本。旧版改回另一场景的原稿，已保存场景的记录保持不变。新版进程内 API 在模型调用前拒绝过期试写，拒绝过期保存和重复提交。重新取样后同时保存篇幅与手写备注，旧版恢复后新版仍可读到只归因篇幅的版本记录。没有新增执行命令、许可或扣额。
- 后端 5 文件 37 项，桌面 4 文件 20 项，TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。模型返回使用固定样例，仅验证处理流程，不计入用户盲评。小红书及混合套件继续暂停。本次未验实际安装包与远端模型。

### 普通稿件分项参考

2027 年 1 月 2 日，基线 `ad08895751`，实现 `892c9000c2`。使用本地合成稿件。基线中 3 篇只改标题、3 篇只改正文，两组各占总数一半，均无建议。修复后标题和正文各按实际改动且可参考的 3 篇计算，分别给出问句标题、缩短篇幅建议。反例仍计入对应分母，忽略过的标题建议不会因暂停正文而重新出现。

- [分项参考回归](../../tests/plugins/test_operations_edit_focus.py)核对只参考标题、只参考正文、恢复整篇、改回原文、偏好迁移及独立主题隔离。核对模型输入，未提供被排除部分的统计。临时 API 对重复修改、过期推荐及跨主题请求返回冲突。作品、偏好值及审核记录保持原样。
- [桌面组件](../../apps/desktop/src/plugins/operations/writing-edits.test.tsx)覆盖键盘选择、改动说明、只读状态、提交内容、回执丢失及清除待采纳推荐。[五进程回读](../../evals/operations_platforms/edit_focus_rollback.py)依次验证旧版建稿、新版只参考标题、回退后整篇不参与且可单独保存口吻、再升级保留选择、明确恢复后旧版可用。旧版为基线插件。更早不识别整篇暂停的版本不在保证范围。
- 后端 4 文件 31 项，桌面 3 文件 12 项，TypeScript、改动文件 ESLint、项目 12 项检查与桌面构建通过。仅做隔离回归，未调用实际模型，未计入二期盲评。小红书及混合套件继续暂停，旧安装包不含本次修改。

### 普通稿件改稿建议

2027 年 1 月 2 日，[普通改稿回归](../../tests/plugins/test_operations_writing_edits.py)在 `22efcb1fc8` 复现改回原文后仍建议缩短、其他场景的新稿挤掉相关依据、无法暂停单篇及资料移除后仍能收到旧推荐。使用当前业务、主题和写作偏好范围内的本地合成稿件复核。

| 核对范围 | 结果 |
| --- | --- |
| 改稿统计 | 比较生成记录和当前稿，同一作品取当前版本。变回原文不再计票。先按场景筛选，再取改稿建议样本。只换图不贡献文字习惯。 |
| 参考与撤销 | 可以查看标题和修改前后字数，暂停或恢复单篇。标为「不像我」的当前版本不贡献正向建议，撤销反馈后可重新核对。已忽略的建议和旧版的忽略记录均受保护。 |
| 过期防护 | 来源失效、图片撤回再授权、空依据变成有依据时，过期操作不能直接采纳。只提供结构化改稿统计，核对摘要、原文及标题不随改稿统计发给模型。 |
| 回归边界 | 本机后台与交接 9 文件 63 项、桌面 10 文件 37 项、TypeScript、改动文件 ESLint、项目检查和桌面构建通过。仅使用知乎、微博的合成记录。生成期间变更资料使用测试回调。未测试小红书、模型效果或本人偏好达标率。 |

## 采集来源与写作训练室

[训练室多图送审](../../tests/plugins/test_operations_training_images.py)通过隔离业务和真实 HTTP 入口核对图片顺序、主实拍、旧素材、撤权后重授、提交期间撤权、修订与防重。[桌面交接](../../apps/desktop/src/plugins/operations/topic-training.test.tsx)检查增图及调序后确认失效。跨版本核对见[六进程演练](../../evals/operations_platforms/README.md#训练室多图送审)。

[试写选材测试](../../tests/plugins/test_operations_training_selection.py)从超过 100 条的历史资料和另一网站的公开正文中选材，核对传给测试模型的节选、日期、引用关系和独立待审稿。错误主题、调试资料、非公开、撤回、正文不完整、同编号正文变化和生成中撤权均不能产生有效新稿。已提交版本不生成发布排期。[桌面回归](../../apps/desktop/src/plugins/operations/training/selection.test.tsx)覆盖跨页、切换平台、移除、过期链接及原版依据核对。

[离线 Chrome 正文演练](../../evals/operations_platforms/article.mjs)在日语目录栏目里经过示范、两份独立验证、预览与明确入库。训练室接口读回同一条公开资料的版本节选，只扣一次资料额度，无长期复用、模型调用或自动发布。未使用真实网站或付费模型评估写作质量。

### 训练记忆的暂停与失效

2027 年 1 月 2 日，`bd85f72b17` 的[离线回归](../../tests/plugins/test_operations_training_evidence.py)复现关闭自动积累后仍使用既有候选、依据失效后试写仍携带旧要求、生成期间支撑资料被回收后仍保留结果。修复后对照学习记录、训练室实际组装的提示和偏好试写输入。仅使用知乎和微博的本地标识，不连接真实账号或付费服务。

| 变动 | 验收结果 |
| --- | --- |
| 暂停和恢复自动积累 | 候选不再进入暂停期间的新练习，直接添加的要求仍可用。恢复后按有效支持数重新判断。 |
| 原稿或引用资料变化 | 失效练习保留历史，学习记录提供查看入口。三篇支持降至两篇时不再作为稳定写法。恢复同版资料后可重新计入。 |
| 同文重复和撤回 | 一篇多次批改仍只计一票。相同手动要求与自动候选只提供一次。撤回批改不删除用户独立设置的要求。 |
| 点击确认或生成中变更依据 | 新版前台传入所见规则的依据标记，即使规则仍存在也会拒绝过期确认。测试回调在生成期间移除所用资料，训练和试写均拒收旧结果。不影响实际输入的变化不阻止保存，重复请求不产生第二份记录。 |

桌面写作及训练组件 9 文件 34 项、本机后台与交接 8 文件 55 项、TypeScript、改动文件 ESLint、桌面构建及项目检查通过。没有用合成批改推断模型写作质量或替代本人盲评。暂停中的小红书场景和混合回归未执行。

## 公开稿件的来源版本

- [后台回归](../../tests/plugins/test_operations_publication_sources.py)使用临时业务、实际来源与本地图片。检查同文转私有、撤回、调试数据、跨主题、正文不完整、视觉审核途中改文，以及拿到命令后来源失效。失效后不应新增写许可或提交记录。历史稿件增加引用时同时核对保留和新增的版本。
- [桌面审核](../../apps/desktop/src/plugins/operations/content-review.test.tsx)检查引用不可用时禁止审核、保留取消排期入口，刷新后回传当前卡片的来源摘要。旧窗口对无整理版本的稿件需刷新并使用配套后台。覆盖本机测试，未向真实网站发稿。

### 补全后重新送审

[正文补全与引用复核](../../tests/plugins/test_operations_source_refresh.py)覆盖从截断正文补读、两次补读追溯原始引用、保留富文本与配图、取消旧排期、授权撤回、文件损坏、迟到确认与幂等重放。重新人工批准后，以临时业务和模拟桌面回执验证重启、一次发布命令、断线和两次只读核对。核对期间再次补读不会触发重复发布。

[离线 Chrome](../../evals/operations_platforms/source-refresh.mjs)加载桌面组件和构建样式，连接临时 Profile 的私有接口。覆盖窄宽窗口、长文展开、取消以及两条引用分别确认。没有自动生图或发送内容。未验证真实站点提取、外部发布或跨电脑回退。

[引用历史迁移](../../tests/plugins/test_operations_portable_citations.py)在两个独立配置中连续恢复，核对原引用及补读后的正文。历史未带走无关记录、旧提取内容或私有旧版。配图重新授权后才能更新引用。移除历史、修改当前正文或降低格式号，即使重算外层摘要也会被拒绝。[旧插件回退](../../evals/operations_platforms/citation-rollback.py)在独立进程用 `01ae8f3316` 恢复普通备份并拒绝格式 7。未在第二台实体电脑验证。

[创作卡业务迁移](../../tests/plugins/test_operations_portable_creative.py)在两次独立还原后检查原账号、换号切回、同图撤权后重新授权、响应丢失和单独的人工审核。重新计算清单摘要后，修改账号位置、正文、真实观察、移除关联凭据或降级格式仍须在安装前拒绝。跨主题同时存在格式 7 历史正文与格式 8 创作卡时，两者分别核对。旧格式的网页分发、定时收件、拟稿与视觉辅助授权也在恢复时清除。[六进程演练](../../evals/operations_platforms/creative_transfer_rollback.py)检查三图顺序、旧版拒收及回退再升级。

## 原编辑页或列表不可用时回退版式

- [后台验证](../../tests/plugins/test_operations_web_lesson_versions.py)覆盖跳过中间版本、历史上限、账号与栏目隔离、过期或重放、旧记录无编号、停用和删除。[桌面验证](../../apps/desktop/src/plugins/operations/web-automation/lesson-versions.test.tsx)检查目标版本、账号切换、结果不明时不重试和错误回执。
- [离线浏览器演练](../../evals/operations_platforms/README.md#从普通页面回退草稿与评论版式)从同站首页恢复规则。草稿重新验证两次，评论回退时没有读取正文或增加收件。[旧插件交替读写](../../evals/operations_platforms/lesson_versions_rollback.py)核对回退后没有沿用验证进度、旧版删除后不复活。真实网站、账号和平台改版未验。

## 自定义网站的评论通知教学

- [独立管理](../../tests/plugins/test_operations_web_notification_library.py)覆盖原列表不可用、取消接收后撤销、旧版规则、错用其他栏目的确认、删除后重放、身份切回、失去接管和收件保留。[桌面用例](../../apps/desktop/src/plugins/operations/web-automation/notification-library.test.tsx)验证窗口切换、回执丢失后只重读，以及旧后台不检查网页。
- [按栏目纠错](../../tests/plugins/test_operations_web_notification_sections.py)覆盖同版式不同用途、跨栏误用确认、单独冻结和回退。实测[同页三栏](../../evals/operations_platforms/notification-lesson.mjs)在目标被遮挡时停止，先标出视频再改选文章，只读取文章评论。未在网页产生点击或滚动。单栏与三栏分别验证了列表标签和关联标题。
- [回退到单列表版本](../../evals/operations_platforms/notification_rollback.py)以 `49ee0e444b` 的实际插件建立旧库。升级时不继承旧权限，回退后旧预览不能接收。第二次升级时两个栏目的进度分别保留为 2 次和 0 次。旧版重新示范会冻结分栏进度，旧版移除网站后不留教学记录，已接收的消息仍可查看。此次使用独立解释器和临时目录，未覆盖安装包切换。
- [收件回执](../../tests/plugins/test_operations_web_lesson_recovery.py)只在相同栏目、页面、账号、接管及原始 90 秒内返回最近一批对应的新增和跳过数量。使用 SQLite 只读连接复核。切换、过期、冻结、跨栏、重复导入和附带原文的核对请求均被拒绝。[消息列表](../../apps/desktop/src/plugins/operations/comment-inbox.test.tsx)覆盖旧后台、响应丢失、异常计数及人工核对。[草稿](../../apps/desktop/src/plugins/operations/web-automation/draft-lookup.test.tsx)和[评论](../../apps/desktop/src/plugins/operations/web-automation/notification-sections.test.tsx)覆盖窗口隐藏后迟到的预览及读取许可。
- [本地进度测试](../../apps/desktop/src/plugins/operations/site-comment-actions.test.tsx)覆盖评论状态筛选、人工接手、取消和确认办结、切换来源、跨主题只读、响应丢失后重读。消息接口检查旧修订拒绝、同一办结请求幂等和重复收件后进度保留。处理记录不给出网站已回复结论。
- [核对原评论](../../tests/plugins/test_operations_site_comment_origin.py)检查同文不同编号、跨栏拒绝、超时、错误摘要、重放、改稿、换账号与办结。[桌面验证](../../apps/desktop/src/plugins/operations/web-automation/notification-origin.test.tsx)覆盖视口遮挡、切页、等待期间改文和网页复用原行。[离线 Chrome](../../evals/operations_platforms/notification-origin.mjs)在标签、关联标题、单栏与三栏四组页面中验证同文重排只读原编号。复制使用测试剪贴板，未操作真实网站。[六步回退](../../evals/operations_platforms/notification_origin_rollback.py)保留旧版人工处理及已复核草稿，拒绝旧引用和旧版收件的推断定位。
- [手动回复登记](../../tests/plugins/test_operations_site_reply_checks.py)核对重复登记、旧窗口、切换账号、停收后处理、人工结论、独立业务导出和其他主题的可见范围。[交互测试](../../apps/desktop/src/plugins/operations/site-reply-checks.test.tsx)核对取消、响应丢失后只重读及未发出后必须重新复核。
- [核对本人回复](../../tests/plugins/test_operations_site_reply_evidence.py)覆盖原评论优先、单次许可、时间重叠、改文、回复编号冲突、重复使用、到期和换账号。四组[离线 Chrome](../../evals/operations_platforms/notification-self-reply.mjs)检查仅在用户确认且原文、署名和时间均可核对时才读取本人回复，核对后仍由人工决定。合成页独立提供回复，不证明真实网站投递。[五进程回退](../../evals/operations_platforms/site_reply_evidence_rollback.py)验证观察结果不会被旧版按未发出退回。
- [单条拟稿](../../tests/plugins/test_operations_site_reply.py)从真实收件流程建立测试记录，使用本地模型传输验证零工具、输入边界、费用归属、重新登录、并发接手、敏感内容、业务导出和预算耗尽。[桌面操作](../../apps/desktop/src/plugins/operations/site-reply.test.tsx)验证取消、人工修改、复核后才能复制、改文与切页时丢弃迟到的复制结果，以及响应丢失后只重读。[六步回退](../../evals/operations_platforms/site_reply_rollback.py)检查旧版接手和办结、复核草稿恢复、旧凭据失效及无重复调用。未测真实评论发送或付费模型效果。
- [网页接管与逐条确认](../../tests/plugins/test_operations_site_approval_epoch.py)覆盖主动交还、接管超时、跨站评论编号相同、换号再切回、旧编辑器检查和丢失回执。旧确认不得产生外发命令、许可或扣额。多站选择中任一项失效须整批拒绝。[分发升级回退](../../evals/operations_platforms/site_approval_rollback.py)核对既有排期与原图引用、新旧确认隔离和重复请求。
- [本站答复](../../tests/plugins/test_operations_site_answers.py)覆盖明确记忆、同题复用、账号与主题隔离、过期、人工干预、撤回、防止旧决定恢复、用量去重、翻页和业务导出。[桌面验证](../../apps/desktop/src/plugins/operations/site-answers.test.tsx)覆盖手写、改文、复核、接手、取消和丢失撤回响应。[离线同批对照](../../evals/operations_platforms/site_answers_pair.py)中，六条评论含两条完全重复和一条只差标点的近似问题。新旧版本复核结果相同，本地模型传输请求从 6 次降为 4 次。未测真实模型费用、答复质量或发布成功率。
- [桌面往返测试](../../apps/desktop/src/plugins/operations/comment-inbox.test.tsx)从平台菜单打开本站评论教学。打开时不自动勾选、读取或接管，接收后刷新对应列表。确认释放接管后按原业务、主题、平台和来源跳转。业务切回后的旧请求不再打开网页。
- [服务端回归](../../tests/plugins/test_operations_web_notification_lessons.py)检查先示范再独立验证两次、冻结与回退、账号和主题切回、取消后重新勾选、暂停、关闭接收评论、正文替换、旧确认重放、重复入库、业务导出后在独立目录恢复。未产生写许可或外发动作。
- [结构回归](../../apps/desktop/src/plugins/operations/web-automation/notification-list.test.ts)覆盖可见列表标签、标题关联、隐藏内容、多义列表、私信标记、异常编号及敏感文本。[离线 Chrome](../../evals/operations_platforms/notification-lesson.mjs)将实际面板、网页脚本、临时业务库连通。选择前不读正文，确认前不传正文，重复接收仅保留两条人工消息。尚未使用真实站点验证，不代表支持任意列表、私信或自动回复。

## 手动网站的空白草稿字段

- [入口查找](../../apps/desktop/src/plugins/operations/web-automation/draft-entries.test.tsx)验证同站、用途和登录身份，排除外站、私有、重复和异常结果。四种离线 Chrome 组合均从首页查找两个合规入口，先改变地址确认旧选择失效，再标出选定入口，不触发点击或导航。完成示范与验证后回到首页，只有匹配的入口显示「路径已验证」。

- [新建页示范](../../apps/desktop/src/plugins/operations/web-automation/draft-route.ts)在四种原有路径外，按空白表单、唯一主标题和站内账号识别用途。原路径与新路径分别验证两种正文编辑区。更改用途后，示范确认、已生成的预览和最终填入前检查均会停止。后台契约拒绝未核准字段、自由网址和未知用途。旧后台不接收扩展规则。

- [纯文本编辑区](../../apps/desktop/src/plugins/operations/web-automation/draft-fields.test.ts)验证空白、多行、明确的正文语义、保留换行、字面文本及只读保护。与原生文本框各做一轮离线 Chrome 演练，改变编辑器或账号时停止。每轮只有单次明确确认的合成填稿，无提交和额外网络请求。

- [后台契约](../../tests/plugins/test_operations_web_draft_lessons.py)核对未认证、过期确认、身份与接管变更、重复样本、未冻结直接替换和额外文本均被拒绝。两次独立验证后，命令、动作和写许可仍为空。
- [离线 Chrome 演练](../../evals/operations_platforms/draft-lesson.mjs)在合成站点上加载桌面教学组件，连接临时业务库。覆盖两种版式、同页变化、独立验证、冻结和回退。监测原生字段取值、赋值、提交、模型与额外网络请求。 验证后手动核对本地草稿长度，检查标题超限、正文上限未知、私有稿隐藏与页面临时改变上限。
- [查找较早的普通草稿](../../tests/plugins/test_operations_web_draft_lookup.py)覆盖公开范围、先过滤再翻页、同名改文、来源缺失、排期变更和大列表查询。[桌面测试](../../apps/desktop/src/plugins/operations/web-automation/draft-lookup.test.tsx)核对切换身份、过期结果和旧后台。四组[离线 Chrome](../../evals/operations_platforms/README.md#查找较早的普通草稿)分别覆盖原生字段、纯文本编辑区、写入后页面复原和账号切换，均只传送一次。[真实插件跨版本及业务备份恢复](../../evals/operations_platforms/draft_lookup_rollback.py)后保留未确认的同文防重，没有迁移授权。
- [单次填写](../../apps/desktop/src/plugins/operations/web-automation/draft-transfer.ts)在用户勾选并确认后填入合成样稿，再打开空白页面核对防重。取消、账号变化、超限、已有输入和许可过期时不传送。丢失回执后不重试。真实站点登录、受控富文本编辑、网站自动保存与发布结果仍未验收。
- [重绘后核对](../../evals/operations_platforms/draft-lesson.mjs)在离线 Chrome 中运行十二组，含四组按标签识别的字段。六组稳定页面经重绘核对后确认文字。其余六组在填入后延迟复原正文、等文替换编辑区、切换账号或出现验证码，均保留未确认。各组只传送一次，重开页面不能再次填写。另测冻结的页面、失焦、晚到的首次回执及已登记回执的重复查询。
- [可见标签核对](../../apps/desktop/src/plugins/operations/web-automation/draft-fields.test.ts)覆盖原生关联标签、直接包裹控件的标签、重复编号、隐藏、矛盾与示范后改名。另用四组离线 Chrome 演练验证普通稿和训练稿各一次稳定读回，另两组分别在写入后更改标签和还原正文，均保留未确认。网页标签、控件编号与原始名称不进入教学接口。
- [标出标题和正文](../../apps/desktop/src/plugins/operations/web-automation/draft-locate.test.tsx)与[后台复核](../../tests/plugins/test_operations_web_draft_lessons.py)覆盖旧后台、原确认到期、切换账号、页面遮挡、同址导航、输入内容和过时结果。十六组离线 Chrome 各自标出两个字段，检查没有滚动、聚焦、点击、读写字段值或改变验证进度。遮挡时停止。八组正式确认后核对文字成功，其余八组在编辑区或身份变化时保留待核对。评论分栏的两组浏览器演练复核了共用的描边逻辑。
- [标签识别与回退](../../evals/operations_platforms/draft_fields_rollback.py)在同一临时目录交替加载旧版 `2493d97ff9` 和开发版。旧版预览在改版后失效，旧版无法核准新规则。新版消费许可后模拟失联，回退并重新验证原版式，再次升级仍只保留一条未确认记录。十步演练还覆盖独立停用后旧版拒绝使用、删除后过期确认被拒，以及旧版重新学习后仍不能重复传送。没有连接真实站点或发送稿件。
- [草稿规则独立管理](../../tests/plugins/test_operations_web_draft_library.py)与[桌面回归](../../apps/desktop/src/plugins/operations/web-automation/draft-library.test.tsx)核对角色、主题、接管、凭据用途、规则修订、换页和身份切换。四组[离线浏览器演练](../../evals/operations_platforms/draft-library.mjs)移除入口后从普通页面停用规则，再模拟删除回执丢失。只重读状态，不重复删除。正式稿与训练稿的填写核对记录保留。
- [历史填写核对](../../tests/plugins/test_operations_web_draft_history.py)在规则删除后核对登录身份、网站、主题、历史关联、翻页与未确认筛选。查询不返回稿件、内容摘要、网址、原账号或凭据。四组离线 Chrome 在删除后、公开页核对前后分别读取，验证普通稿、训练稿、未确认和署名不一致的显示。公开证据不能改变原填写状态。
- [业务迁移回归](../../tests/plugins/test_operations_web_draft_lessons.py)覆盖已读回与未收到回执两种尝试，分别连续两次导出恢复。相同站点和身份下同文仍拦截，其他站点保持独立。归档未带走登录账号、预览票据、原尝试编号或教学记录。移除防重条目后即使重算外层清单摘要也拒绝恢复。仅在本机隔离目录验证。
- [填写记录核对](../../tests/plugins/test_operations_web_draft_checks.py)先丢弃填写回执，再用已验证的前台搜索和正文规则读取合成公开文章。核对重复消费、同网址改文、多地址同文、署名变化、早于填写的时间、换账号与跨主题隔离。核对后原尝试仍为结果未确认，未添加素材、行动或发布回执。[离线浏览器](../../evals/operations_platforms/draft-observation.mjs)使用同一临时业务，独立提供公开页，不证明第三方发布成功。
- [直接核对](../../tests/plugins/test_operations_web_draft_public.py)在最近搜索不包含目标作品时，覆盖停用规则、地址撤回、采集关闭、换账号和一次性许可到期。[桌面测试](../../apps/desktop/src/plugins/operations/web-automation/draft-public.test.tsx)核对切页、取消、敏感控件、署名不符和回执丢失。[离线 Chrome](../../evals/operations_platforms/draft-direct.mjs)验证普通稿、训练稿及原编辑页清空后仍能独立比对。合成公开页只由演练提供，未证实实际网站收录。[四进程演练](../../evals/operations_platforms/draft_public_rollback.py)覆盖旧版填写、新版核对、回退后查看结果及接管变化后不可重用许可。
- [逐地址核对](../../tests/plugins/test_operations_web_draft_evidence.py)覆盖两个网址命中后原页改文、署名变动后继续核对、同一改文去重、连续改文、跨日归集、翻页变动和空闲轮询。[桌面测试](../../apps/desktop/src/plugins/operations/carryover-drafts.test.tsx)核对撤销、换号、丢回执和旧后台。[离线 Chrome](../../evals/operations_platforms/draft-direct.mjs)核实三个公开地址、同一改文再次检查、取消确认、撤销和没有重复传送。历史观察来自用户主动核对，未验证真实发布或平台收录。
- [新旧插件交替演练](../../evals/operations_platforms/draft_evidence_rollback.py)检查旧版摘要接入、旧版再次比对、冲突失效、再次升级后保留结论和重启。业务迁移仅保留同文防重，清除临时主题后原站内证据随归属记录删除。

## 失联窗口在提交前结束准备

开发分支新增[查看占用任务](../../apps/desktop/src/plugins/operations/workspace-browser-header.tsx)。[轮询和原记录测试](../../tests/plugins/test_operations_stop_preparation.py)覆盖同账号跨主题定位、只读检查、同一占用已更换命令及回到原主题后重新确认。跨账号槽位仅提示占用。窗口测试核对发布、评论两类地址，业务或轮次不符、主题已归档、断线和无效动作编号时不显示链接。等待放弃草稿期间如果占用消失，关闭该次跳转，不清除编辑。离线演练从另一个主题定位到唯一原记录，在原主题以外未取得结束入口。尚未用安装包验证该导航。

开发分支在 T02 和 T08 增加[操作员确认测试](../../tests/plugins/test_operations_stop_preparation.py)。新窗口不会自动释放写入。仅对第一次执行的图文发布和主动评论，原动作详情会核对心跳、终端代次、当前业务与主题、账号槽位和实际账号的两层占用。已经发过许可、存在回执或提交痕迹、旧版领取、原窗口重连、占用转移和主题切换都不能凭旧确认结束。两个窗口同时确认只生效一次。旧记录和新任务在详情中分开，单独的执行器错误码不能产生人工结束标记。

[断线演练](../../evals/operations_platforms/README.md#写入领取与断线验证)在两个模拟客户端争用发布和三个模拟客户端争用评论时，各实际等待 16 秒再操作。确认后原窗口再次申请许可均被拒，零许可、零点击、没有新任务，保留一次原额度消耗。使用临时数据库、真实私有接口和合成网页控件。未验证真实账号、平台草稿、实际关窗或安装包。已经取得许可的任务仍需核对结果。

## 已审核通知的占用定位和逐项核验

开发分支增加[通知准备结束测试](../../tests/plugins/test_operations_stop_notification.py)。原窗口失联后，回复和回关方案仅在首次执行且全部步骤均未发放许可时可由用户确认退回待审核。保留原方案、历史和额度占用。两个窗口并发确认只能生效一次，其他主题只读查看时没有入口。切换主题、原窗口恢复、已有部分证据、重试和旧版任务均不能沿用旧确认。

[离线 Chrome 验证](../../evals/operations_platforms/README.md#写入领取与断线验证)在首个许可之前关页，等待心跳失效后重新确认，原命令不能提交或覆盖新状态。另一轮先发放点赞许可再关页，结束请求与后续回复许可都被拒绝，原窗口报告未点击时仍需核对。两轮均未自动重发。合成页面不代表真实平台的执行结果，尚未验证安装包或实际设备。

开发分支将同一业务和账号的通知写入关联到原消息。[私有接口与审批测试](../../tests/plugins/test_operations_message_review.py)验证原消息归属、实际账号持有者变更及只读核对期间不提供写入入口。[桌面测试](../../apps/desktop/src/plugins/operations/notification-progress.test.tsx)覆盖记录不在当前列表页时的进度更新。上一次核实的步骤保留，人工完成的步骤不计为新的自动执行。

[离线 Chrome 演练](../../evals/operations_platforms/notification-handover.mjs)在回复许可发放后丢弃响应。点赞一次，未点击回复发送，已核验的点赞和未确认的回复分开显示。直接重试被拒。单独确认重新核验后，演练先完成执行窗口登录检查，再从合成网页核对原评论下的同文回复。两项最终均有证据，消耗一次额度。另测网页接管、手机交还及手机回复匹配。没有实际平台写入，尚未验证安装包和真实账号。

## 窗口退出后的只读占用恢复

上次包内升级演练曾在窗口退出后遇到账号占用。窗口演练会等任务自然结束。另用[两个隔离进程](../../evals/operations_platforms/window_loss.py)复现原版插件领取评论核对后直接退出，未发送结果。修复前，新窗口在心跳失效后仍不能接手。修复后，约 15.6 秒时原核对已经结束，新窗口可以领取登录检查。评论保留原来的一次提交记录、一次计费和未知状态，没有自动重发或新增许可。该演练没有提交前基线，只能人工核对。

[只读测试](../../tests/plugins/test_operations_read_endpoints.py)覆盖两个接手窗口竞争、原窗口仍活跃、休眠唤醒和占用已转移。[写入测试](../../tests/plugins/test_operations_write_attempts.py)覆盖写入许可发放前后均保留原占用、核对断开后重新申请只读检查及迟到结果隔离。仅验证开发分支后台与本机临时业务。安装包强制退出、真机断线与真实平台响应仍待验证。

## 三个客户端与八个主题的轮询

12 月 22 日 · 增加占用记录入口后，重跑[本地负载矩阵](../../evals/operations_platforms/README.md#多终端轮询与主题轮转)。1、4、8 个主题分别搭配 1、2、3 个模拟客户端，九组各 112 轮，共 2,016 次轮询，每轮领取一个只读任务。所有主题均得到服务，冷门主题最长等待未超过一次完整轮转。8 主题、3 客户端一组的 336 次轮询中，P50 为 66.147 毫秒，P95 为 92.699 毫秒。该组热点主题领取 63 次，其余主题各 7 次。使用源码和临时 SQLite 数据库，未测设备网络延迟，也未把本轮数字用于跨版本提速结论。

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

- [人工对照演练](../../evals/operations_platforms/android-lab/compare.mjs)使用两台 Android 11 模拟器和第 6 版收件 APK。四次丢失登记响应均各查一次。离线 Chrome 展示同笔记两条候选，取消、确认、撤销后均无新增来源或执行命令。合成页面中两条完整通知经独立审批各回复一次。使用合成 USB 枚举、桌面确认和网页，未接触真实平台。[旧插件回退](../../evals/operations_platforms/comment-upgrade.py)验证旧版撤回能清除新版对照。

- [双机联测](../../evals/operations_platforms/android-lab/README.md#评论和计数的登记响应中断)使用两台 Android 11 模拟器和收件 0.4。四份手机评论登记各丢弃一次响应，分别查询一次，编号与原回执全部相同。撤回前切换主题再切回，旧确认被拒，刷新后只撤回一条。两条完整网页通知各在合成页面确认一次回复。缺评论编号的一条仅供人工核对。
- [升级演练](../../evals/operations_platforms/comment-upgrade.py)使用编号前的 `4a1e0842b8` 真实插件写入。历史记录补号后，旧插件可以继续增删。撤回线索 3 后新建线索 4，原来两条及其回执保持不变。另用原版 v0.3.0 验证旧接口拒绝和重新升级后的状态。
- [回归](../../tests/plugins/test_operations_shared_inbox.py)覆盖登录退出再恢复、主题切换、相同设备摘要前缀、并发重放和撤回。撤回移除该条关联及显示编号，保留事件防重摘要和账号范围内的递增计数。彻底删除主题后计数清除。旧桌面只发送线索 ID，仍按当前账号和主题限制删除，缺少新版的撤回确认复核。

USB 枚举、确认弹窗和网页通知为本地测试输入，未验证真机、真实账号和第三方平台提交。

### 手机回复登记与网页防重

T07 的[双机演练](../../evals/operations_platforms/android-lab/README.md#手机回复登记与网页防重)在两台 Android 11 模拟器上使用第 7 版收件应用。两个来源精确匹配一条网页评论。模拟人工登记后两处均显示已办结，重复请求被拒。切换主题、撤回第二台的线索、网页再同步后没有产生新回复、写入许可或扣次。另一条评论独立审批后在合成页面回复一次。四次分享响应丢失各查询一次，缺编号对照与撤销也已通过。

[后台测试](../../tests/plugins/test_operations_phone_replies.py)覆盖并发登记、失效审批、原消息编辑、切换主题、来源变更、接管、排队和未知结果。[桌面测试](../../apps/desktop/src/plugins/operations/phone-observations.test.tsx)验证确认、取消、关联状态及登记响应中断后只读查询。桌面和两台模拟器分开验证，模拟器使用合成 USB 枚举、窗口焦点、原生确认及网页通知。登记表示用户确认，不证明手机已向第三方平台发送。

### 评论分工、交还与迁移

T01、T07 和 T15 的[后台用例](../../tests/plugins/test_operations_phone_assignment.py)检查两部手机竞争、手机与网页同时操作、交还后授权问答重审、清空来源、重新打开业务、同账号其他位置及迁移恢复。确认接手后旧审批无效，计划跟进仍可打开原通知。明确交还后不自动执行。已办结与待核对的手机回复均保留对应的防重记录。

[两轮双机演练](../../evals/operations_platforms/android-lab/README.md#手机回复登记与网页防重)使用两台 Android 11 模拟器和第 7 版收件应用。首次接手、拒绝竞争、核实未发、交还和改派均符合预期。撤回接手手机的来源后保留分工，重新同步仍只登记一次。另一条独立评论在离线页面经审批回复一次。分工与办结由私有接口模拟人工确认，未验证真机、真实回复或自动传送。

### 接手手机预览审核过的回复

[双机联测](../../evals/operations_platforms/android-lab/README.md#接手手机预览审核过的回复)使用两台 Android 11 模拟器及第 8 版收件测试 APK（SHA-256 `eabb96340566dd104163e7d49f66d167c5cd4b80749a30f3462615c3f8989627`）。两轮均在原评论人工审核后指定接手手机。取消确认保留手机接收机会，随后只读取一次已审核文字。第二轮另用另一部手机的分享来源别名提交准备请求，后台拒绝。手机只显示本次账号、评论编号和合成回复，切到主屏后接收关闭。登记结果前交还限制仍有效。另跑普通预览、正文建议、丢失响应与离线试稿箱交接，均通过。

[私有接口回归](../../tests/plugins/test_operations_phone_reply_drafts.py)覆盖并发读取、来源撤回、运营计划变更、评论变化、重新分工和两分钟交还限制。两分钟边界用测试时钟验证。桌面选稿界面单独测试，USB 枚举和系统确认使用测试输入。未验证真机、真实 Wi-Fi 传输、第三方平台发送或旧桌面与新 APK 混用。此能力需要配套桌面源码，不在此前 Mac 预览包内。

### 回复预览的显示回执

[双机中断演练](../../evals/operations_platforms/android-lab/README.md#核对手机显示回执)以第 8 版收件 APK 显示已审核的合成回复。登记前丢失请求时，保留原手机预览，取消一次再核对后成功登记。登记后丢失响应时，查询一次即可恢复。两种情况都只交出一次回复文字，保留原接手状态。未使用真实账号。

[接口回归](../../tests/plugins/test_operations_phone_reply_receipts.py)覆盖并发回执、设备或编号不符、摘要错误、过期、撤回来源与切换主题后再切回。失效不能推断手机未显示，核对成功也不能推断平台收到回复。界面、主进程和模拟器分别验证，USB 枚举、焦点与确认操作使用测试输入。

### 手机回复的网页只读核对

12 月 22 日 · 开发分支完成[两轮核对中断演练](../../evals/operations_platforms/android-lab/README.md#回复核对窗口中断)。接手手机直接填写实际回复、先预览再改写两条路径都通过。离线 Chrome 在匹配后关页，新窗口在心跳有效期内不能接手，过期后保留原分工并提示重新确认。新检查期间拒绝迟到的旧成功回执，新结果匹配后才办结。涉及的手机回复无写入许可或回复扣费，日报只补充一次。[切换主题测试](../../tests/plugins/test_operations_phone_edited.py)确认旧摘要不能重放，原手机仍持有分工。普通通知另用[逐步核对测试](../../tests/plugins/test_operations_message_review.py)验证已确认步骤不重做，执行中的写入仍保留原占用。仅验证源码、模拟器和合成网页，真实网络、真机及包内强制退出仍待验。

T02、T07 和 T15 的[跨端核验](../../evals/operations_platforms/notification-handover.mjs)用合成手机来源及显示回执，实际经过私有接口、消息审核、命令领取和离线 Chrome。未找到、作者不符、嵌套在其他评论下、两条相同回复均保持接手。最后一次在原评论下找到唯一一条账号和文字都一致的回复才办结。五次均未触发输入、点击或提交，网页写入许可和回复扣次均为零。手机与网页接管后的既有核验分别复跑通过。

[接口回归](../../tests/plugins/test_operations_phone_reply_checks.py)覆盖并发重复请求、来源撤回、领取前切换主题、旧执行器与迟到回执、资料迁移防重。[页面用例](../../apps/desktop/src/plugins/operations/reviewed-notification-page.test.ts)检查原作者、原笔记、评论编号、回复作者、隐藏内容、加载中和重复候选。匹配只证明测试网页显示了相同的回复，不能证明由特定设备发出。第三方平台实际展示的作者及回复结构仍需单独验收。

### 手机实际回复的跨端核对

[两轮双机演练](../../evals/operations_platforms/android-lab/README.md#核对手机填写的实际回复)分别在人工直接接手和预览后改写时运行。第 9 版收件测试 APK 的 SHA-256 为 `b02a64cd166674200dfcbd1358d8607c9f6b11d9cc29a4aa5a50c710a095e47e`。两台 Android 11 模拟器分别分享同一评论，接手手机输入合成回复。离线 Chrome 先展示不匹配的原方案，再展示匹配的实际文字。前者保持接手，后者办结。未通过手机接口传送填写原文，核对未输入或发送评论。每轮五条登记响应丢失，均仅查询原事件。合成输入、USB 枚举、系统确认和离线通知不能代替真机与真实平台验收。

[接口回归](../../tests/plugins/test_operations_phone_edited.py)覆盖非接手设备、撤回、重复事件、旧版结果、重新核对和禁发。核对只说明页面存在本账号的相同文字，不能证明发送设备。

### 手机评论统计与迟到回执

[双机日报演练](../../evals/operations_platforms/android-lab/README.md#手机回复的日报与补充记录)在桌面构建 `061d005e67` 之后的源码上完成，使用第 9 版收件应用。两台手机分享同一评论，经过接手、交还、改派和预览，日报只计一条。第一轮网页按手机输入核实一条，第二轮人工登记一条，两轮自动回复成功数均未增加。确认后刷新，各自只补充一份记录，原快照不变。

[接口与日报测试](../../tests/plugins/test_operations_phone_quality.py)检查跨日办结、时区变更、旧版时间缺失、重复核对、主题隔离和手动批次排除。桌面测试验证打开原办理主题中接手时间最长的评论。模拟器采用合成输入与网页，没有验证真实账号的数据质量或运营转化。

### 手机协作统计随业务迁移

T15 的[中断恢复演练](../../evals/operations_platforms/portable-rollback.py)在首个主题文件落盘时退出，目录未出现半份业务。重试后保留两条接手记录、一份日报补充和一条待核对回复。旧版 `1992246c0c` 与 `061d005e67` 插件均拒绝新备份及恢复目录。新版重开后没有重建收件箱、命令或执行许可。

[迁移测试](../../tests/plugins/test_operations_portable_phone_quality.py)验证两次迁移、原评论改写核对和待核对试稿共存、交还、人工核对及损坏备份拒绝恢复。桌面入口区分原消息和迁移记录。使用本地临时目录及合成业务，尚待跨电脑验证。格式 6 是桌面构建 `061d005e67` 之后的开发版功能。

## 人工试运营样稿的手机交接

开发分支新增[同文试稿跨日互斥和停止后核对](../../tests/plugins/test_operations_trial_recovery.py)。同主题同平台的两份同文稿并发交接只向一部手机返回文字。另一份显示原日期与核对编号，不能替原稿登记。解除后旧确认不可重放。原试运营结束或重新登记后，只有能核对交接原文的记录可以补登或确认清空，旧稿不恢复执行。新一轮的样稿统计排除原交接记录。

[离线 Chrome](../../evals/operations_platforms/trial-sightings.mjs)在试运营进行中与停止后分别验证正常响应及丢失响应。四轮各形成一份人工登记，没有外发命令。使用临时业务和合成分享，未在真实手机或平台上复验。

另在专用 Android 11 模拟器和离线 Chrome 中运行[停止后登记演练](../../evals/operations_platforms/android-lab/README.md#人工试运营样稿交接)。使用 `3e7c0b0f8e` 配套第 10 版收件和试稿箱，核对两个 APK 摘要。收件只传送一次，明确选择离线试稿箱后停止试运营。桌面补登时丢失响应，重新查询原记录仍为第一版，试运营保持停止。未执行真实平台发布。

跨日副本回读另用 `c434aef98d` 和 `3e7c0b0f8e` 两份插件归档及各自核对摘要与签名的 ZIP 包内后台。两版均不能在已升级主题库中向第二部手机再交付同文副本，也不能把作品登记到另一日期。回到新版后原交接可登记一次。缺少交接摘要的旧版只能按存储的标题和正文比对。未覆盖旧客户端的全部文本变体。

本项从 `c434aef98d` 本机预览包开始提供。需使用配套桌面版本和[第 7 版收件应用](../../apps/android-share/README.md#交接人工试运营样稿)。两份 Android 测试 APK 在本机 `apps/desktop/release/validation-android-share-7-LobnOQRz/`，只供本地核验，不能用其他临时签名覆盖安装。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| share.apk | 29089 | `999e45a74abb93fca0f5beaa370073afb2fe3e34174dcf9638025ed648b6f1bb` |
| composer.apk | 8609 | `07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89` |

[并发验证](../../tests/plugins/test_operations_phone_trials.py)覆盖两台手机同时领取、旧确认、已登记发布、敏感稿件、排期稿隔离和人工解除。一次交接只向一名领取者返回正文。未决记录不自动过期，解除需单独核对。

[两轮模拟器演练](../../evals/operations_platforms/android-lab/README.md#人工试运营样稿交接)使用合成业务、USB 枚举和电脑确认，真实运行 Android 11 应用、主进程传输代码和私有 HTTP 路由。系统选择器曾在只剩蓝牙时直接启动蓝牙组件。现改用应用内选择，并在交出全文前复核目标安装信息。离线试稿箱仅在第二次选择并确认后取得完整标题和正文，未生成真实平台动作。另通过缺编号评论和旧分享回执回归。真实设备、不同接收应用的转发行为、实际发帖和回执仍待验证。

[交接后登记](../../tests/plugins/test_operations_trial_reports.py)验证计划刷新、跨日补登、重复地址、过期确认与复盘日后的核对。两轮[离线窗口演练](../../evals/operations_platforms/android-lab/trial-report.mjs)接续 Android 11 试稿箱收文。工作台与手机连接面板显示同一次待核对交接。用合成账号和作品链接登记，正常和丢失响应两轮均各提交一次，再从私有接口读回同一条记录。未产生平台发布、写入许可或经营指标。未验证外部作品的实际归属与发布事实。

开发分支新增[交接后同文线索](../../tests/plugins/test_operations_trial_sightings.py)。同一业务、主题、账号和站点的手机分享及用户确认入库的文字共同匹配，撤回或替换线索后拒绝旧选择。网页内容被原地更新时仍核对入库时的标识。[两轮离线 Chrome 演练](../../evals/operations_platforms/trial-sightings.mjs)使用临时业务、合成手机分享和真实登记接口。选择候选网址前表单为空，选择后无写入。人工确认后正常返回或丢失响应各登记一次，刷新读回后均没有创建发帖命令。未验证真机、真实账号和转载识别，人工确认仍必需。

[三进程回退演练](../../evals/operations_platforms/trial_sighting_rollback.py)分别使用 `3e7c0b0f8e` 插件源码归档和本机预览 ZIP 的包内后台。ZIP 的 SHA-256 与记录一致，解包后通过严格签名校验。旧版能读到待核对状态，拒绝直接按新版选择的线索登记。重启新版后再核对，产生一份人工登记，未生成外发动作。仅运行包内后台，未覆盖安装或启动旧版界面。

### 用已验证的正文步骤核对试运营作品

[六组 Chrome 演练](../../evals/operations_platforms/article.mjs)使用临时业务、合成登记、三种正文布局及两种语言路径。加载中的正文没有返回文字。每组先比对一致的样稿，修改网页段落后再次比对，工作台和手机连接面板分别读回两次结果。核对期间没有产生新的网页请求、资料或发布许可。独立预览后仍可按原流程入库。

[接口测试](../../tests/plugins/test_operations_trial_web_check.py)覆盖不同路由、重复登记、修改原稿、禁止采集、权限变化、指标补录与过期确认。预览不能同时用于入库和核对。结果只表示当时的公开文字是否一致，未证明真实作品归属或平台提交成功。已在 `c434aef98d` 本机预览包验证。

### 公开署名与发布日期

[独立授权](../../tests/plugins/test_operations_trial_byline.py)覆盖登记后更换主题时区、缺少时区的历史记录、预览后正文变化、版式改变、撤销、过期和回执重放。仅在再次点击核对后读取，重新校验同一网址与正文，工作台和手机面板显示各自的署名和日期结论。账号归属及实际发布事实仍需人工核对。

[六组 Chrome 演练](../../evals/operations_platforms/article.mjs)在三种布局、两个路径下分别比较主题时区的午夜、前一秒和多重标记，署名使用相同、不同及重复的作者链接。各组均未导航到作者页面。只有普通入库确认才产生资料和采集扣次。网站和登记为合成数据，未使用真实平台或重打桌面安装包。

### 试运营作品与经营指标归因

[隔离回归](../../tests/plugins/test_operations_trial_attribution.py)覆盖工作台登记、跨设备同作品不同稿件编号、补录、同一字段重新核对、旧记录迁移、生成中的计划、缓存策略和引用旧读数的经营建议。原始记录可查看，未解决差异的读数不进入自动研读。旧版已有差异记录首次重开时补做停用，再次打开时不重复改写。

[六组离线演练](../../evals/operations_platforms/article.mjs)均经真实私有路由比对受控网页，核实同一读数暂时退出及重回分析、先前周判断保持停用。使用合成指标，未在真实经营活动中检验误判率和建议效果。旧版程序没有这套归因检查，回退后请先暂停自动决策并核对存在差异的样稿。

### 旧版回退和格式 4 恢复

[跨版本演练](../../evals/operations_platforms/README.md#试运营指标争议期间回退)在旧版源码与原版 Mac 包内后台分别复现争议读数进入计划、缓存方向和周建议仍生效。开发分支加入[旧版保护](../../plugins/operations/trial_rollback.py)后，两轮旧版均不再采用这些依据。原始收藏和旧版补录的咨询在新版复核一致后重新可用，停用的建议仍为历史。另在隔离配置里恢复备份，先核对没有活动业务、执行许可和搜索技能，再独立恢复并重新教学。

[备份测试](../../tests/plugins/test_operations_portable_trials.py)覆盖再次迁移、缺失记录、额外授权字段、替换作品、暴露读数及清单降级。[回退测试](../../tests/plugins/test_operations_trial_rollback.py)覆盖历史差异、旧客户端覆盖尝试和读数可见性的准确还原。反向兼容验证限于这些读取路径。未测试跨电脑覆盖安装，`9e50be89fe` 预览包没有本次保护，`c434aef98d` 预览包已验证。

### 未决试稿迁移与旧版保护

开发分支的[已登记试稿迁移测试](../../tests/plugins/test_operations_reported_handoffs.py)覆盖原稿与回执不符、再次备份、同业务跨主题防重、另一业务隔离和未决记录混合。待核对与已登记发布分开计数。手动发布的争议保留格式 4，同时包含手机交接时使用格式 5，再合并手机评论统计时为格式 6。工作台与手机面板提示原迁移状态，新版拒绝在同文稿件上再次登记。

[三进程演练](../../evals/operations_platforms/reported_handoff_move.py)分别在 `3e7c0b0f8e` 和 `c434aef98d` 的归档插件及核对摘要、签名的 ZIP 包内后台运行。前者恢复并再次导出，新版仍显示一条已办结记录。后者不接受格式 5，业务未部分写入。每轮在新配置重新登记同一平台后，手机不能再次取得同文稿件。使用本机独立配置，未验证真实跨机传输、真机及平台结果。

T02、T15 的[交接迁移测试](../../tests/plugins/test_operations_portable_handoffs.py)覆盖新配置重启、提前解除、核对失效、再次备份、跨主题重复交接和混合格式校验。原电脑可用核对编号与迁移记录对照。结果不明时保留限制，核实已发布后仍拦截同稿，不生成平台回执。

[跨版本演练](../../evals/operations_platforms/README.md#待核对手机试稿迁移)使用旧版 Git 归档及原版 Mac 包内后台分别运行。旧版拒绝打开受保护目录。新版源码重启后核对成功，重新添加平台无法重传。未验证两台电脑间的真实迁移、真机收件或平台发布。

## 教学、分享与回收站

[删除与恢复回归](../../tests/plugins/test_operations_recycle_lessons.py)验证软删除后仍可核对原试跑或取消尚未授权的领取。恢复后不再接受删除前打开的网页或手机确认。主题彻底删除和模拟 31 天后业务到期时，会清除对应的教学、规则历史、文章索引和手机来源，保留防重记录。其他主题的教学仍可读取。移除网站和解除无线绑定的确认框另行说明不可恢复的影响。

[回退期间清理](../../evals/operations_platforms/upgrade_teaching.py)在 v0.3.0 原始插件及新版回读时均未发现残留的网页教学或手机关联。另用 `03ed71a499` 插件在临时业务库复现永久删除后的残留，升级后与再次打开时均确认清理完成，原文章事件和练习卡防重记录仍在。验证覆盖本机数据库逻辑删除，不涉及用户备份、外部账号或设备文件。

## 练习卡领取中断与取消

T01–T03 增加[取消与发放许可并发](../../tests/plugins/test_operations_phone_lessons.py)及[跨版本恢复](../../evals/operations_platforms/upgrade_lesson.py)。仅当原设备的未发许可记录与执行尝试一致，且不存在许可、回执及在途提交时，才可以显式取消。旧记录缺少证据时保持待核对。取消后不能再使用原样例编号，其他设备已经打开的确认也会失效。

[两台 Android 11 模拟器与本地网页练习板](../../evals/operations_platforms/android-lab/README.md#练习板回执)实测许可发放后中断，只保留核对入口。另一次丢弃领取响应，重新连接原手机后确认取消，未发放许可、未存卡。用户重新选择素材并确认后取得一份许可、一张卡和一份回执。双机加网页争用另跑两轮，网页先领取时手机保存零次，手机先领取时只保存一次。确认由测试脚本提供，使用离线教学场，未验证真实平台。

## 手机分享与教学的跨窗口确认

T05、T07、T08 新增[手机操作的确认范围](../../plugins/operations/phone_review.py)。主题切走再返回，旧确认不能登记评论、计数或文章，先前已关联的原文与回执仍可用。教学场存卡时，领取记录和最终许可须属于同一次确认。授权后切换主题可以重新核对原回执，不会生成第二份许可。见[教学与回执测试](../../tests/plugins/test_operations_phone_lessons.py)。

[Android 11 模拟器联测](../../evals/operations_platforms/android-lab/README.md#确认期间切换主题)使用私有接口模拟另一窗口切走后返回。试跑预约后切换时没有调用手机试跑，也没有存卡或写入许可。评论登记确认期间切换时，旧请求与只读查询都被拒绝，零分享、零回复。新确认后，三条评论、两份计数及文章最后名额的丢包核对通过。另测网页和两台模拟器竞争同卡，手机先领取和网页先领取各一轮，每轮仅有一份许可和一份回执。枚举、确认框及网页侧操作使用本机夹具。早期本地包 `a77f453456` 不含本轮保护。

### 手机试跑和存卡前的核对

在 `5136d31a2d` 上使用 Android 11 模拟器和教学场 2.0。后台已发放存卡许可，响应返回桌面前，另一个窗口切走主题再切回。修复前桌面调用了一次存卡，手机显示已存 1 张。修复后同一场景存卡调用为零，手机显示已存 0 张。桌面保留待核对状态，没有撤销或重发许可。

[桌面主进程](../../apps/desktop/electron/android-lesson.ts)在手机读取样例前后核对原窗口的业务确认，比较原应用、前台窗口、演示账号、练习内容和一次性编号。存卡前重新核对当前持有人和许可期限。[两部模拟器的离线演练](../../evals/operations_platforms/android-lab/README.md#试跑和存卡前的最后一次核对)中，八组中断结果如下。

| 中断时机 | 组数 | 实测 |
| --- | ---: | --- |
| 试跑预约后或状态返回途中切换主题、停止共享 | 3 | 手机试跑调用为零，无存卡许可 |
| 领取后、请求许可前停止共享 | 1 | 存卡调用为零，原设备可取消领取 |
| 存卡许可发出后切换主题、停止共享或丢失响应 | 4 | 每组一份许可，无存卡调用或回执，不能取消领取 |

另四组覆盖网页存卡、手机存卡丢失响应后重连、两部手机与网页先后竞争。每组只保存一次。USB 枚举、窗口确认和网页输入由测试程序提供。真实手机、无线网络和最终核对到设备接收之间的并发变化仍待验证。现有 `62a9439f58` 包早于本次修复。

### Mac 轻量包与 Android 教学场联测

[双端联测](../../evals/operations_platforms/android-lab/README.md#从-mac-测试包操作离线教学场)使用 `67c05c64ce` 的真实 Mac 窗口及包内后台，两台 Android 11 模拟器分别完成两次示范、一次试跑。两轮均从手机控件确认草稿为「书店一日」，关闭桌面后由包内独立进程核对业务库。两轮均未产生外部动作。

| 场景 | 桌面许可数 | Android 存卡调用数 | 手机实际卡片数 | 本机回执数 |
| --- | ---: | ---: | ---: | ---: |
| 只读确认许可已落盘，手机停止共享 | 1 | 0 | 0 | 0 |
| 核对原许可并保持前台 | 1 | 1 | 1 | 1 |

第一轮查看进度后仍只允许核对，未提供取消领取或再存卡。第二轮从手机存卡参数核对同一份本机许可。USB 枚举、系统确认、用户选择和窗口焦点为受控输入。真实设备授权、无线连接、原生确认和实际平台仍待验证。两轮不是 168 小时长测的一部分。

## 手机原图导出的授权与换线

[桌面窗口测试](../../apps/desktop/src/plugins/operations/accounts.test.tsx)核对收到登录身份变化后断开原连接、移除截图。账号、授权版本和业务暂停状态变化后，素材库会关闭已打开的手机记录。主进程在最终素材核对后再核验前台和设备身份。写入后的授权发生变化时保留待核对登记，旧副本核对期间发生变化时不覆盖上次结果。

开发分支在 `a77f453456` 构建之后新增导出前的授权核对。桌面只向当前配置、业务和选中主题请求一张素材的授权信息。账号重新绑定、登录身份变化、切换主题、人工接管、素材撤回或恢复会使之前的确认失效。旧后端缺少核对信息时，新桌面拒绝导出。原有待核对传输仍可在同一设备只读核对。

本地临时目录和 Android 11 模拟器均运行[换线演练](../../evals/operations_platforms/android-lab/transfer.mjs)。两次确认分别切换账号绑定与主题后再恢复，每次均为零写入、零文件核对、零待核对任务。之后重新确认，写入一次并丢弃响应。重新连接后核对原文件和复用检查各一次，撤回后拒绝再次导出。ADB 实际写入模拟器，设备枚举、用户确认、断线和 USB 与 Wi-Fi 切换使用夹具。仍需真机验证。手机文件系统和本地数据库没有共同事务，已经开始写入的文件不能保证撤回。

### 换线时的待核对记录

在 `f5366dae4c` 上，原 USB 写入调用还未结束，另一窗口用模拟 Wi-Fi 核对同一部手机。原目录暂时不存在时，[主进程](../../apps/desktop/electron/android-export.ts)错误地把记录结算为目录缺失，清除了待核对标记。现在核对开始时若原写入调用仍未结束，仅凭目录缺失不会清除标记。找到与原图摘要一致的完整文件仍可确认。写入完成后立即收到目录缺失的结果也需要单独再核对一次。

[中断演练](../../evals/operations_platforms/android-lab/README.md#原写入尚未结束时换线)在本地目录和 Android 11 模拟器各运行一次。模拟写入请求在创建手机目录前中断，五次核对分别看到写入未结束、空目录、仅有临时文件、成品内容不符、原目录已移走。前四次均保留待核对状态，最后一次记录为目录缺失。每步重新读取本机历史，其他配置不可见。没有再次写入。另测一次已落盘但响应丢失，核对和复用合计只写入一次。

[文件检查](../../evals/operations_platforms/android-files.mjs)另拒绝临时文件和成品并存及失效的目录符号链接。只有当前桌面进程能判断它的 ADB 调用是否仍在运行。重启后依靠本机待核对记录及原路径的实际状态。手机已移动的副本、远端命令结束时刻和真机文件权限仍不能从本机记录推断。

## 手机网址与网页来源的协同验收

### 从手机线索复用网页资料

开发分支用[独立及双模拟器演练](../../evals/operations_platforms/android-lab/README.md#栏目文章与双机分享)验证两台 Android 11 模拟器通过第 10 版营运收件分享同一网址。网页资料仅保存一份。将第一台手机的复用确认移到第二条线索、撤回线索后使用原确认，两种请求均被拒绝。仍有效的线索可以单独核对和选择原文。两台设备需要不同的测试标识。默认标识相同时，演练拒绝启动双机操作。

[桌面复用面板](../../evals/operations_platforms/phone-material.mjs)在本地 Chrome 确认加入后，故意丢弃响应。重新核对只读取已有设置，未再次提交。按次日日期查询，加入后有一份可用资料，取消后为零。全程一条采集扣费、无新网页请求、无发布动作或写入许可。[接口测试](../../tests/plugins/test_operations_phone_article_materials.py)还验证跨主题切换、登录变化、来源被修改、替换、撤销、回收及复用设置变化都会作废旧确认。

使用临时工作区、合成文章、真实测试 APK 和模拟器系统分享。USB 设备列表、前台焦点和人工点击由演练提供。未在真机、实际局域网或新安装包验证，未调用外部模型。

### 跨版本与异常恢复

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

### 试用文件与开发增量交接

[交接工具](../../scripts/releases/local_preview.py)从提交读取[版本与摘要](../local-preview/build.json)，核对既有预览包的 DMG 和 ZIP、两份构建记录、内嵌运行时与轻量工具清单。试用目录只提供 DMG、说明和校验文件。开发目录单独提供 Git 增量、基线、构建与交接提交。生成时用仅持有基线的临时仓库接收增量并核对提交与目录树，不改原工作区。已记录的签名和镜像验收仅适用于对应的文件摘要。

[交接回归](../../tests/scripts/test_local_preview.py)覆盖缺少基线、接收后创建独立工作树、未跟踪文件排除、旧目录保护、构建后产品发生变化、内外提交不一致、非干净构建和安装文件被替换。生成和接收演练不启动桌面端或网页，不作为其他设备实测。

### 跨站作品的选题对比依据

2027 年 1 月 2 日，基线 `82de8c419a`，实现 `2aa771954f`。在分发原指令记录的计划版本下，用当前公开原稿、资料签名、图片顺序和连续授权重算原审批依据。原指令缺失、原稿失效、来源改变或配图撤权后，不再向选题提供该反馈。修改无关计划项不应丢失反馈。历史分发记录保持原样。

- [定向回归](../../tests/plugins/test_operations_site_feedback_basis.py) 覆盖同一原稿多次修订、同一站内作品的不同地址、未来记录、延迟到达和过期读数、零值、撤回、资料和图片变化。前三篇独立同类作品的标题、日期和读数在[桌面](../../apps/desktop/src/plugins/operations/topic-feedback.tsx)可查，模型输入只包含用户选定的作品标题、平台类型、方向。
- [四进程演练](../../evals/operations_platforms/site_feedback_rollback.py) 使用五份合成分发记录。旧版将同稿的两版计入前三篇，读数为 0、80、50。新版选用 0、50、4，本篇读数 9 对应的建议由「换个角度」变为「继续深挖」。旧依据失效，用户的自动对比选择保留。回退时撤销的选择没有恢复，撤回配图后原稿不再用于比较。五份记录、五次提交许可与五笔本地额度记录均未增加。
- 后端 6 文件 62 项、桌面 4 文件 10 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。另复跑双站分发超时回退。仅用隔离样本，未运行小红书相关测试，未调用真实模型或访问站点。未执行两项经过完整选题生成流程的测试，未测实际采用率。

### 单轮拟稿名额与执行回执

2027 年 1 月 2 日，基线 `25e7d66863`，实现 `ac007211a4`。两个工作线程在同一次收件执行中分批拟稿，基线触发 6 次，修复后合计最多 3 次。执行中断后，即使账号租约仍有效，自动和手动拟稿的迟到结果均不能写入。

[并发专项](../../tests/plugins/test_operations_inbox_attempts.py)覆盖同轮竞争、失败占用、下一轮恢复、跨阶段旧请求、独立租约、同条防重、人工接管、存稿与结果一起回滚、重开和主题隔离。[多站轮换](../../tests/plugins/test_operations_inbox_rotation.py)通过本地模拟传输执行 3 次文本请求，核对 3 条待补充事实、3 次用量记录及 3 条本地模型记账，未产生外部操作、命令或写入许可。[桌面回执](../../apps/desktop/src/plugins/operations/inbox-attempts.test.tsx)区分名额、消耗和中断后未保存的结果，旧记录不推算数量。

本轮独立后端 4 个文件 39 项，桌面 19 个文件 92 项，项目检查 12 项、TypeScript、改动文件 ESLint 和桌面构建通过。构建仍提示 advancedChunks 已弃用。未运行小红书及混合测试，未用真实账号或付费服务，未打包或验证升级回退。

### 多站拟稿跨轮分配

2027 年 1 月 2 日，基线 `13fdcca3ac`，实现 `81bf876346`。基线每轮从固定站点开始，四站持续有新评论时第四站无法获得名额，两个繁忙站点也无法轮流获得第三个名额。现在按主题、账号位置和站点授权绑定记录已占用名额的顺序，优先处理近期未轮到且有合适新评论的站点。每轮最多尝试三条。登记拟稿占用与更新顺序同事务完成。

- [独立轮换回归](../../tests/plugins/test_operations_inbox_rotation.py)共 9 项。四站连续四轮每站各获得三次机会，双站第三个名额交替分配。覆盖敏感评论、空站、账号变化、撤回单站授权、跨主题隔离、重开、模型返回失败与存储中断。未入选的旧评论不自动补拟。调用真实文字会话配合本地模拟响应时，三次请求只携带单条公开评论及空补充事实，按原用量记录计三次，无发送任务或写入许可。
- [桌面回归](../../apps/desktop/src/plugins/operations/inbox-rotation.test.tsx)验证按需查看和刷新下轮顺序，排除未授权及未确认身份的站点，暂停、接管和旧后台无顺序时不作预测。
- 独立后端 3 文件 30 项、桌面 16 文件 77 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅本机合成数据及离线模型响应，未访问真实平台、调用付费服务、跨版本进程演练或打包。小红书和混合测试继续暂停。

### 定时收件的当前身份核对

2027 年 1 月 2 日，基线 `b681e76f70`，实现 `dba4c6e8c5`。前台评论栏目教学和后台定时收件分别管理。基线复现了登录状态不明或仅有昵称摘要时仍可选择定时站点、当前身份与上次确认不一致时仍发起读取。新版要求当前明确登录并匹配原站内账号。保留已有授权，允许取消，其他已核实站点继续运行。手动收件仍须在网页重新检查。

- [独立双站后端](../../tests/plugins/test_operations_scheduled_identity.py)使用两个临时站点，12 项通过。覆盖身份不明、需安全验证、已退出、无稳定标识、记录冲突、不同账号、撤销权限与重新授权。领取前后分别中断身份，再切回原账号仍拒绝旧请求。新一轮可重新收件，不重复入库，未确认身份的站点不会进入拟稿。
- [桌面专项](../../apps/desktop/src/plugins/operations/scheduled-identity.test.tsx)验证勾选状态与暂停原因、只允许撤回、原账号恢复、网页任务状态和自动拟稿暂停提示。不显示未确认的账号标识。
- 桌面 15 文件 73 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅验证离线样本和临时数据库，未访问真实平台，未做跨版本进程演练或重建安装包。小红书与混合测试继续暂停。

### 自定义网站教学冻结与复验

2027 年 1 月 2 日，基线 `c21496985d`，实现 `c5d6970c0d`。基线复现了规则冻结后重新示范或回退，旧版已验证过的页面能够再次计数。新版在每个主题、网站、站内账号和栏目内保留最近 12 个不同教学文档的摘要。重新示范或回退时验证进度归零，近期页面不能再贡献验证次数。旧版没有留存的摘要无法补查。

- [独立后端回归](../../tests/plugins/test_operations_lesson_revalidation.py)使用临时目录、合成站点与本机 HTTP 接口，9 项通过。覆盖草稿与评论规则回退、手动停用、改版前后、旧版无原因记录、过期预览、清除规则、账号切换后再切回、各栏目隔离和摘要保留上限。验证没有收件、填写、外部操作、许可或扣额。
- [桌面专项](../../apps/desktop/src/plugins/operations/web-automation/lesson-suspension.test.tsx)验证确认前展示变动部位、管理页区分版式变化和手动停用、原因未知时不猜测。重新示范后旧提示消失。
- 桌面 12 文件 252 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。自动审批因混合测试涉及已暂停的小红书用例拒绝了原后端组合，改用独立文件。未运行混合回归、跨版本进程演练或真实网站测试，未重打安装包。

### 逐条网页回复批准回执

2027 年 1 月 2 日，基线 `7adb457534`，实现 `6c69cd59e9`。原先单条批准的响应丢失时只能重新打开消息。新版在原窗口用独立核对编号查询最新一次发送批准，核对原评论、复核版本、办理主题、当前账号和原命令。找回后刷新消息进度，仍须由网站回执核实回复。没有匹配的本机批准时不推测平台结果。

- [后端专项](../../tests/plugins/test_operations_site_reply_approval.py)共 7 项。验证独立编号不可用于发送，异主题、不同账号、替换草稿、修改原评论或原命令均不能误认。新批准替代已过期的旧批准，后续只读核对不取代发送记录。写入历史失败时命令和扣额一起回滚。
- [桌面断线](../../apps/desktop/src/contrib/operations-site-reply-receipt.test.tsx)验证只携带核对编号读取原记录、未确认时不重新展示发送按钮、再次核对不发送、关闭原评论后忽略迟到结果。
- [六进程回读](../../evals/operations_platforms/site_reply_approval_rollback.py)覆盖旧版复核、新版批准、旧版领取并返回提交不明、新版查回并单独核对、旧版写入核对回执和新版重开。一次模拟发送、一次只读指令、一次发送许可、一次本机回复扣额。另复跑[双主题超时](../../evals/operations_platforms/site_expiry_rollback.py)与[跨站分发批准回读](../../evals/operations_platforms/distribution_approval_rollback.py)。
- 后端 10 文件 94 项、桌面 11 文件 55 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。只使用本机合成评论和离线响应。真实网站、安装包未验，小红书及混合测试继续暂停。

### 跨站分发批准回执

2027 年 1 月 2 日，基线 `311edda1e4`，实现 `edc5f1ce69`。原稿确认窗口丢失响应时，原先只能刷新整份分发记录。现在同一次批准与每个站点的分发记录在同一事务写入。桌面只查询原批准的本机回执，核对站点集合后标记对应分发记录。批准已入库不能证明网站已经发布。旧版没有批准回执时不推测结果。

- [后端专项](../../tests/plugins/test_operations_distribution_approval.py)共 8 项。两个窗口复用相同批准编号只有一个成功。回执写入失败时，所有站点、指令和扣额整体回滚。账号切换、另一主题、不同原稿、排期、视频摘要、自动核对和采样授权分别校验。已取消的任务可查回原批准，不恢复执行。
- [桌面专项](../../apps/desktop/src/plugins/operations/site-approval-receipt.test.tsx)覆盖两站原记录定位、旧任务排除、缺失或冲突时再次只读查询、视频不重传。请求信息仅保留在当前窗口，关闭后通过分发总览核对。
- [五进程回读](../../evals/operations_platforms/distribution_approval_rollback.py)在新版批准后回退，旧版将一站处理为提交不明，取消另一站。再升级和重开均找回两条本机记录。全程两条原分发指令、两次模拟扣额、一次上传许可、一次最终发布许可。另复跑[分发超时](../../evals/operations_platforms/distribution_expiry_rollback.py)和[回复超时](../../evals/operations_platforms/site_expiry_rollback.py)。
- 后端 8 文件 80 项、桌面 5 文件 18 项、12 项项目检查、TypeScript、改动文件 ESLint 和桌面构建通过。仅使用隔离配置、本机合成稿与离线响应，未访问真实平台，未生成安装包。小红书及混合测试继续暂停。

### 跨站分发超时与接管恢复

2027 年 1 月 2 日，基线 `1b27db4abc`，实现 `410cf1fb7f`。分发列表和作品详情按同一条指令显示超时状态。未领取的任务可结束，领取后结果不明只允许核对。手动核对先处理该指令的超时，释放原占用并更新定时采样进度，保留已有读数和原额度。

- [分发回归](../../tests/plugins/test_operations_distribution_expiry.py) 复现七个旧版失败和两个读取窗口边界失败。网页领取、上传和最终提交许可三个阶段分别超时，均验证只能只读核对。接管再交还、隔天才处理超时，不得重开过期的自动核对。自动读取在入队、页面操作与回执写入时核对时限。手动更新不重复采集旧时段，已核实的早期数据不丢失。
- [四进程双站演练](../../evals/operations_platforms/distribution_expiry_rollback.py) 基线分别批准抖音和 B 站合成稿。新版结束未领取的站点，接管并交还网页。回退后旧插件仍将原自动核对入队，再升级时新版拒绝派发。两次手动只读请求之间模拟超时，旧回执不覆盖新任务，最终核对公开计数。全程共两条原始分发指令、两次本地扣额、一次最终提交许可。
- 定向后端 6 文件 64 项、桌面 4 文件 13 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。提交后复跑分发及网页回复两组四进程演练。仅使用隔离业务和合成数据，未访问真实平台，未验证异机安装或连续长测。本批未重打安装包。

### 网页回复超时恢复

2027 年 1 月 2 日，基线 `f0e04b7aed`，实现 `2bb3202309`。原版六项失败。未领取的发送任务过期后显示结果不明，核对请求先登记超时、再比对页面版本，导致操作被自身产生的版本变化拒绝。新版先核对所属主题、原消息与页面版本，在同一写事务中处理该条超时并校验回执归属。

- [本地回归](../../tests/plugins/test_operations_site_expiry.py) 区分未领取、已领取但未发许可、已发许可和只读核对超时。未领取可退回原草稿，已领取只允许核对。两个并发窗口只能创建一条核对任务，后台已处理时旧页面失效，同主题其他指令不受影响。[桌面提示](../../apps/desktop/src/plugins/operations/site-readback.test.tsx) 对应三类超时。
- [四进程演练](../../evals/operations_platforms/site_expiry_rollback.py) 交替加载基线和新版插件。两个主题各有一条原始发送指令，各占一次模拟上一日额度，合计一次发送许可。未领取的主题保留草稿，另一主题回退后只领取核对。再次超时并升级后，旧核对回执不能覆盖新请求，最终核对成功。未模拟连续运行时长。
- 后端定向 6 文件 62 项、桌面 3 文件 23 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。仅使用隔离业务、合成账号和本地响应。此次未重新打包，上批 `1d408119ce` 轻量包不包含本项修复。

### v0.5.0 网页回复核对与回执重传

2027 年 1 月 2 日，Apple Silicon 本地轻量包来自干净提交 `1d408119ceb7287ae2e6e3ea1f7cb237e932da8a`。应用标识 `com.jihuisoftware.operations.preview`，临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-1d408119ce/`。DMG 校验与只读挂载通过，镜像和 ZIP 的运行时清单一致。构建目录、镜像和 ZIP 内的应用均通过严格签名校验。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-1d408119ce-local-arm64.dmg | 478124869 | `c7480f810e8e2f7859e8c686c3dc595eacf4500bae5191cb5a6ed6095b10c0d1` |
| Operations-Agent-0.5.0-1d408119ce-local-arm64.zip | 484846988 | `13d6905208620c01f8351261535029b6c293c04cad456e5f89c70f383e533f40` |

- [跨包核对](../../evals/operations_platforms/local_site_readback.py) 分别使用历史包 `d8e7e5c130`、`d304fef102`。合成抖音评论逐条复核，发送结果标为未知。领取核对任务后切换账号再切回，新版拒绝原回执。回退后的旧包只领取新的只读核对任务。再次升级时旧回执不覆盖新任务，相同回执重传不重复结算。每组四步各有一条发送指令、一次许可和一次本地扣额。无真实发帖或回复。旧版直接接收失效回执仍可能误确认。
- [后端回归](../../tests/plugins/test_operations_site_readback.py) 覆盖收件选择、接管与交还、原评论变化、截断和敏感内容、原写入回执、分发与编辑器回执重传。[桌面回归](../../apps/desktop/src/plugins/operations/site-readback.test.tsx) 区分只读重查与原平台人工核对。后端 5 文件 54 项、桌面 3 文件 20 项、TypeScript、改动文件 ESLint、项目 12 项检查与桌面构建通过。
- 与 `d8e7e5c130` 另验同文计票、训练记忆迁移和作品范文评分。五组共 22 步通过。均为包内运行时与隔离数据，未登录或调用真实模型。小红书及混合测试继续暂停。真实网站、异机安装和正式候选长测待验。

### v0.5.0 同文计票与范文去重

2027 年 1 月 2 日，Apple Silicon 本地轻量包来自干净提交 `d8e7e5c130d0f7c3d85470b2baa9732d563366ff`。应用标识 `com.jihuisoftware.operations.preview`，临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-d8e7e5c130/`。DMG 校验与只读挂载通过，镜像与 ZIP 内运行时清单一致。构建目录、镜像和 ZIP 内的应用通过严格签名校验。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-d8e7e5c130-local-arm64.dmg | 478006112 | `59aeb98fd9de68a23b83ab7a98ab5daff8fd4fe721ea20ee9dd3c3a67725f559` |
| Operations-Agent-0.5.0-d8e7e5c130-local-arm64.zip | 484842001 | `6c5245d24bab7673e0bec8cc9e827e04798db21bcb35e5a1fbea489be4dd640a` |

- [同文回读演练](../../evals/operations_platforms/local_training_copies.py) 使用 `local_training_upgrade.py --copies`。历史包 `d304fef102` 和 `661200b403` 各写入三次同文批改与一篇独立范文。新版保留原记录，只计一票，独立范文可供选用。回退只改保留期，再升级核对同文票数、撤销最新意见、增加独立样本和撤销后退回候选。旧版自身仍可能重复计票。
- 与 `d304fef102` 另验训练依据、改稿、作品参考和业务备份迁移。六组共 26 步通过。只运行隔离目录里的合成样本，未登录、未调用真实模型、未外发。
- [同文回归](../../tests/plugins/test_operations_training_copies.py) 覆盖改标题、空白及 Unicode 写法、作品多版本、跨入口重复、结构参考、低分及撤销。离线后端 5 文件 41 项和桌面 3 文件 9 项通过，TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。创作策略原先传入范文读取函数的参数已失效，现改用共用读取入口。按用户要求继续暂停小红书相关及混合测试，该专用入口待复验。

### v0.5.0 作品范文和评分回读

2027 年 1 月 2 日，Apple Silicon 本地轻量包取自干净提交 `d304fef102e6d3359230a943e0eec149f55a16fe`。应用标识 `com.jihuisoftware.operations.preview`，临时签名、未公证、未发布。产物位于 `apps/desktop/release/validation-d304fef102/`。DMG 校验通过，只读挂载的运行时清单与 ZIP 内一致。构建目录、DMG 和 ZIP 中的应用均通过严格签名校验。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-d304fef102-local-arm64.dmg | 478054238 | `4188e428d42d86b2765ec906da7a041ee1f2fe26e635cc3a96507fbcb4db0438` |
| Operations-Agent-0.5.0-d304fef102-local-arm64.zip | 484839191 | `2014350a556feab7d7059c70c801a55bc01899fb01279f9a19fbe67cce4afe78` |

- [作品参考跨包演练](../../evals/operations_platforms/local_writing_references.py) 从 `local_training_upgrade.py --references` 进入。旧包 `661200b403` 曾在回收来源后继续使用相关范文或评分。新包与 `661200b403`、`52b9136b53` 分别完成旧版创建、升级暂停参考、恢复资料后回退、再次升级撤销反馈。核对训练室范文库、写作输入、评分统计和旧版保存的手动要求。原始资料再次恢复时不重建已撤销的记录，计划不变，无审核排期和外部动作。
- 与 `661200b403` 另验训练依据、普通改稿、业务备份二次迁移。五组共 22 步均在隔离目录使用真实包内运行时和合成记录。旧版无本次暂停逻辑，不能用来判断资料失效后的参考状态。
- [离线回归](../../tests/plugins/test_operations_writing_references.py) 覆盖跨平台旧稿、资料版本错配、其他主题撤回共享图片、生成或保存推荐期间依据变化、单独移除与撤销。后端 4 文件 33 项、桌面 3 文件 8 项、TypeScript、改动文件 ESLint、项目 12 项检查与桌面构建通过。没有使用真实账号或付费模型，未运行小红书相关测试，用户盲评、异机安装和正式长测仍待验。

### v0.5.0 训练记忆迁移核对

2027 年 1 月 2 日，从干净提交 `661200b4033873881e69a6c11f9a2ff70afa031d` 构建 Apple Silicon 本地轻量包，应用标识 `com.jihuisoftware.operations.preview`，临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-661200b403/`。DMG 校验通过，只读挂载后与 ZIP 解压应用的运行时清单一致。构建目录、镜像和 ZIP 中的应用均通过严格签名检查。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-661200b403-local-arm64.dmg | 478031357 | `157b8fcbdf794cc40f3fc74f92c1579c0ef48688a3a89fb1660c4ccdb9783fab` |
| Operations-Agent-0.5.0-661200b403-local-arm64.zip | 484831903 | `408e52f65ade3fab159c9f34f3fc9efb0d885f8355abe9e6c52856d892ab3136` |

- [跨包回读](../../evals/operations_platforms/local_training_upgrade.py) 使用 `--transfer`。两份旧包 `52b9136b53`、`d1b69566aa` 分别与 ZIP 中的应用完成六步验证。旧包建立训练并回收资料，新包在同一临时业务重新导出，剔除失效写法。新读旧、旧读新都仅得到停用规则。新包逐条启用后调整保留期，再次备份到独立配置，已启用和未核对的条目均保留且停用。无训练原文、任务或待审稿迁入。
- 另与 `52b9136b53` 完成训练依据和普通稿件改写两组升级、回退、再升级。只用合成记录与包内运行时，未登录、未调用模型。旧备份不带原始依据，无法判断当时的支持篇数。旧版再保存导出可能丢失未核对项。
- [离线迁移回归](../../tests/plugins/test_operations_training_transfer.py) 覆盖身份、主题、平台、去重、撤销、旧格式及归属错配。定向后端 70 项及随后新增的单项分别通过，桌面 38 项、项目 12 项检查、TypeScript、改动文件 ESLint 和桌面构建通过。小红书和混合测试暂停。未覆盖真实账号、用户评审、异机安装或连续长测。

### v0.5.0 普通改稿回读

2027 年 1 月 2 日，干净提交 `52b9136b53dd7158173232d2dfce32549295ccb5`，Apple Silicon 本地轻量包，应用标识 `com.jihuisoftware.operations.preview`。临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-52b9136b53/`。镜像校验与运行时清单比对通过。构建目录、只读挂载镜像和 ZIP 解压应用通过严格签名校验。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-52b9136b53-local-arm64.dmg | 478026870 | `254a2da180f5aaa7becaa9462988cfa67d366bad0e99e18f692d5b35abe74f93` |
| Operations-Agent-0.5.0-52b9136b53-local-arm64.zip | 484822377 | `360f4341cfdd7d2155698c08b75c800105f01149eef68a462aa6adb7312eebcb` |

- 上一份预览包 `d1b69566aa` 读取 `2c3c40ec47` 写入的三篇合成稿。将其中一篇改回原文后，旧版仍提示缩短正文。新版的[普通改稿演练](../../evals/operations_platforms/local_edit_history.py)使用 `--ordinary-edits`，解压副本分别与上述两份预览包交替运行，构建目录应用另与 `d1b69566aa` 交替运行。三组各四个包内进程通过。
- 新版只计入两篇仍有缩写的稿件，不产生建议。再次缩写后核对三篇支持作品并暂停一篇。回退旧版只修改手动口吻。再次升级后口吻和暂停记录仍保留，恢复参考后建议编号未变。采纳、还原后同一建议没有重复出现。原稿、计划和排期未变，未生成新的外部动作。
- 另与 `d1b69566aa` 完成训练记忆回读。旧版不识别普通改稿的逐篇暂停，不应在旧版获取推荐。本次是独立包内进程及[桌面组件检查](#普通稿件改稿建议)，不代表真实账号、真实模型或用户盲评通过。

### v0.5.0 训练记忆回读

2027 年 1 月 2 日，干净提交 `d1b69566aa3cfe85957ea7cc263c78a5a7b61f12`，Apple Silicon 轻量预览包，应用标识 `com.jihuisoftware.operations.preview`。本机临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-d1b69566aa/`。镜像校验和运行时清单比对通过。构建目录、只读挂载的镜像和 ZIP 解压应用均通过严格签名检查。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-d1b69566aa-local-arm64.dmg | 477923121 | `3d19a2f8e9a12516f1b6a674fb91c53fb55c78e122a978a6bb1808ff3bcaa1cd` |
| Operations-Agent-0.5.0-d1b69566aa-local-arm64.zip | 484813095 | `8bdf64bb3f04fec55b1e0a27639367289d815f187e52283b60d11d7f5b0165be` |

- [本地训练回读](../../evals/operations_platforms/local_training_upgrade.py)使用旧预览包 `54864ec6a6` 和 `2c3c40ec47` 分别建库，随后用解压副本升级、回退旧包、再升级。另用构建目录应用与 `2c3c40ec47` 交替回读。三组各四个进程通过。两个旧包均为 0.5.0 开发预览，未用尚无训练室的旧版本替代。
- 三条合成批改中一条关联已回收资料。新版确认候选暂停、显式要求保留、失效意见不再引用。再开启自动积累只得到两票候选。恢复原资料后旧包能再次读取完整写法，在新版撤回关联批改后恢复为两票候选。未发现跨平台训练规则、审核稿或执行任务。
- 本轮是包内进程和[组件回归](#训练记忆的暂停与失效)，不包含真实模型或实际运营账号。提供方调用期间撤回的检查使用测试回调。旧客户端不支持新依据标记，清理资料后应在新版核对记忆再试写。

### v0.5.0 多窗口草稿冲突

2027 年 1 月 2 日，干净提交 `2c3c40ec47c4d9d544e07fabbef1290aa4b636a1`，Apple Silicon 轻量包，应用标识 `com.jihuisoftware.operations.preview`。临时签名、未经公证、未发布。在 `apps/desktop/release/validation-2c3c40ec47/` 运行 `shasum -a 256 -c SHA256SUMS` 可复核本地文件。镜像校验、只读挂载、运行时清单比对及构建目录、镜像、解压副本的严格签名校验通过。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-2c3c40ec47-local-arm64.dmg | 477996958 | `8ab488845ce9b527d968dfe295fd924adb57d98f27b30cb71700ab5812b7f335` |
| Operations-Agent-0.5.0-2c3c40ec47-local-arm64.zip | 484806685 | `4af78f63b90f71280c12901227e15eea7f8a2031066434f08f909787550f3ed6` |

- [保存冲突回归](../../tests/plugins/test_operations_writing_conflicts.py)核对跨主题和过期版本的拒绝行为。两个并发请求和一次重试只获得一份副本及同一回执，改用其他正文或标题重放时拒绝。原工作稿和审批状态不变。
- [编辑器回归](../../apps/desktop/src/plugins/operations/writing/conflict.test.tsx)先复现载入中覆盖新输入、回执丢失后复制请求不一致。修复后验证本机继续输入、后台再修改、已保存副本发生变化、重新打开后重试和取消放弃。桌面 8 文件 31 项、后台与交接 7 文件 47 项、原生写稿、TypeScript、改动文件 ESLint、项目检查 12 项及桌面构建通过。
- [真实窗口与独立写入进程](../../evals/operations_platforms/package-writing-conflict.mjs)只使用合成稿件和隔离配置。上一份本地包 `54864ec6a6` 触发 409 后未提供两版对照。新版使用 `--draft-conflict`，独立进程先改正文，编辑器改标题。打开对照后，后台再次改正文。过期的对照不能另存，刷新后按 Esc 取消放弃，再保留两版并打开本机副本。
- 解压副本分别与 0.3.0 的 `1992246c0c` 和 0.4.0 的 `13b077351c` 交替运行。构建目录应用另与上一份预览包 `54864ec6a6` 交替运行。三组均在临时配置内独立还原保存前后两份备份。保存后原稿保留后台修订 3，另有一份关联原稿的修订 1 工作副本，标题和正文符合预期。另一主题不含这两份内容。没有生成审核稿、任务、命令或写入许可。
- 真实桌面测试使用一个编辑窗口和另一个包内写入进程。丢失复制回执由组件测试注入，未模拟整机断电。旧后台可通过原复制接口回读，但不支持在写入事务内核对新版来源标记。平台窗口演练仍暂停。

### v0.5.0 备份前核对本机草稿

2027 年 1 月 2 日，干净构建提交 `54864ec6a61db241344c22116ef67b27df5cd80f`，Apple Silicon 轻量包，应用标识 `com.jihuisoftware.operations.preview`。临时签名、未公证、未发布。校验目录为 `apps/desktop/release/validation-54864ec6a6/`。镜像校验通过，挂载的 DMG 与 ZIP 包运行时清单一致。构建目录、只读镜像和解压副本均通过严格签名检查。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-54864ec6a6-local-arm64.dmg | 478036923 | `05fe1e3e24d411c18eb513db6023d831016f318aadaf92b25ce0ced3b9325d5f` |
| Operations-Agent-0.5.0-54864ec6a6-local-arm64.zip | 484805429 | `6bb431483e4bf34bc9c247241e5a3b866f46346d095a461a21a2cf44ebf3e811` |

- 上一份 `3a5c5a6b71` 本地包未提示新稿尚未同步。新版[备份流程](../../apps/desktop/src/plugins/operations/business-backup.tsx)检查本机草稿，不向备份接口传递本机稿件。无法完整读取时提示用户，明确选择仅备份后台内容后仍会重新核对。归档结束后再次读取，发现新修改会保留文件位置并提醒重新备份。
- [原生写作演练](../../apps/desktop/src/test-fixtures/writing/first-save-probe.ts)使用真实 IndexedDB 复核业务、配置、主题和多窗口隔离。桌面 7 文件 26 项、后台与交接 6 文件 45 项、TypeScript、改动文件 ESLint、项目 12 项检查和桌面构建通过。
- [真实窗口演练](../../evals/operations_platforms/README.md#仅用本地草稿的-mac-窗口演练)加 `--backup-drafts`。在新版确认单张图片并改标题，旧版补写正文，再次升级后写入临时笔记，切稿并重载窗口。先根据未同步提示选择「仅备份后台已保存内容」，再从提示打开原稿。撤销本机删除、确认内容并保存后，再次创建备份。根据界面显示的两个文件名分别还原到新的临时配置。
- 解压副本与 0.3.0 的 `1992246c0c`、0.4.0 的 `13b077351c` 分别交替运行。构建目录应用另与上一份预览包 `3a5c5a6b71` 交替运行。三组各还原两份。两份都保留两个主题的原工作稿，仅第二份在正确主题多出一篇修订号为 1 的临时笔记。两次还原后均保持业务暂停，素材需重新授权，没有新增执行任务或写入许可。
- 本机检查不覆盖其他设备、其他连接和配置或尚未落盘的其他窗口修改。命令行备份仍只读取后台数据。平台窗口演练继续暂停。

### v0.5.0 首次保存前的本机恢复

2027 年 1 月 2 日，Apple Silicon 本地轻量包对应干净提交 `3a5c5a6b71559fd89d66cdd706cfd3e05c8b461f`，临时签名、未经公证、未发布。校验目录为 `apps/desktop/release/validation-3a5c5a6b71/`。镜像校验通过，只读挂载后核对运行时清单与 ZIP 副本一致。构建目录、镜像和 ZIP 副本均通过严格签名检查。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-3a5c5a6b71-local-arm64.dmg | 478045970 | `1a4638272f84fec792970053b09c2432a4ec0366fcee284bdece43c0fa27644c` |
| Operations-Agent-0.5.0-3a5c5a6b71-local-arm64.zip | 484802764 | `d4ab80e95caee6181faeb2b3682996ad9cae387c98ca0dc3556a6f12b6e223c7` |

- [原生写作回归](../../apps/desktop/src/test-fixtures/writing/first-save-probe.ts)在临时 Electron 用户目录中使用真实 IndexedDB 和离线测试接口。原版复现未保存输入不出现在列表、已接续并保存的旧请求再次出现、离线标题落后于本机修改。修复后核对本机删除和恢复、同一请求重试、继续改稿和原窗口新增输入的隔离。
- 上一份轻量包 `03e2334722` 的真实窗口在切稿后未找到本机暂存。当前包的[本地窗口演练](../../evals/operations_platforms/README.md#仅用本地草稿的-mac-窗口演练)使用 `--first-input`，首次输入后切换文章，重新加载窗口以清空内存里的编辑器。从草稿列表删除并撤销删除，核对标题和正文，最后才显式保存。分别与 0.3.0 的 `1992246c0c` 和 0.4.0 的 `13b077351c` 完成真实窗口交替编辑及这项检查。两组独立读库均确认临时笔记仅在当前主题新增一份，修订号为 1。原有稿件、图序和授权记录核对通过。
- 本机恢复只覆盖已写入本机数据库的输入。未验证突然断电、损坏的本机数据库或跨设备恢复未同步内容。平台窗口演练仍暂停。

### v0.5.0 本地草稿真实窗口回退

2027 年 1 月 2 日，使用同一份已核验的 Apple Silicon 预览包 `03e2334722`，与 0.3.0 的 `1992246c0c`、0.4.0 的 `13b077351c` 各做一组[真实窗口演练](../../evals/operations_platforms/README.md#仅用本地草稿的-mac-窗口演练)。旧包先在临时配置中导出业务，新包在另一空配置恢复，保持暂停。两组各打开三次已打包应用并连接该版的本地网关。每次退出后由该版本独立进程核对两个主题。

| 窗口 | 两组共同通过的检查 |
| --- | --- |
| 首次打开新版 | 草稿中两张图实际解码，字节和顺序与原件一致。用文件选择器选错图被拒绝，匹配后可按 Esc 取消。刷新后只确认第一张，保存标题，工作稿进入修订 2。 |
| 回退到旧版 | 能读到新标题、原有加粗文字、封面和两张图。在旧编辑器里追加一句正文，自动保存为修订 3。 |
| 再次打开新版 | 旧版补写的内容仅出现一次。第一张图仍保留原授权编号，第二张图仍需确认。另一主题的同编号工作稿保持修订 1 和相反图序。 |

两组核对引用、原创声明、数据库完整性及授权范围。未生成审核稿、执行任务、命令或写入许可。仅验证本地工作稿读写。混合平台演练仍停在页面变化暂停检查处，不计为通过。

### v0.5.0 草稿逐图授权

2027 年 1 月 2 日，Apple Silicon 本地轻量包对应干净提交 `03e2334722eeac52630278e6c08fe828701924d6`，应用标识 `com.jihuisoftware.operations.preview`。临时签名，未经公证、未发布。校验目录为 `apps/desktop/release/validation-03e2334722/`。镜像与压缩包摘要已核对，构建目录、只读挂载的镜像和解压副本通过严格签名校验。DMG 与 ZIP 内的运行时清单一致。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-03e2334722-local-arm64.dmg | 478020037 | `a0cd8a757c7d4fd230312669e5f11e683016231d8ef75f7bd4aa1a417197ad23` |
| Operations-Agent-0.5.0-03e2334722-local-arm64.zip | 484802103 | `e38547641846f190255864a807064a18130ba4364b5852abe854c0b9ca6a2204` |

- [私有写稿接口](../../tests/plugins/test_operations_writing_images.py)用临时业务验证封面优先、图片去重、逐图确认及二次迁移。另一主题的确认、旧配置的确认、错图、漏确认、重复提交、过期修订与验证文件期间撤回授权均不能写入。参考图不能取得素材授权。独立运行 6 个文件共 45 项通过。
- [桌面组件](../../apps/desktop/src/plugins/operations/writing/image-review.test.tsx)覆盖确认前比对文件、选错时不上传、取消、编辑期间关闭确认和旧后台的封面操作。写作组件与控制器等 5 个文件共 18 项通过。
- [包内演练](../../evals/operations_platforms/local_workspace_upgrade.py)使用 `--confirm-original --interrupt-restore`。解压副本与 0.3.0 的 `1992246c0c`、0.4.0 的 `13b077351c` 分别交替运行。构建目录应用另与上一份 0.5.0 本地包 `7675bc3be6` 交替运行。三组各八个独立进程，均完成升级、回退、再升级、导入中断与重试、旧版导出和新版导入。使用初次建稿时的合成图片，错图被拒，匹配的单张图片确认后能在同一业务的另一个主题使用。已撤回的封面未被授权，原工作稿未改动，也未生成执行任务。

此批桌面验证使用组件测试。包内进程只读写本地临时业务。后续独立验证见[本地草稿真实窗口回退](#v050-本地草稿真实窗口回退)。

### v0.5.0 共享原图与旧备份回读

2027 年 1 月 2 日，干净构建提交 `7675bc3be6802c71faa6aabc3be21f9834418173`。Apple Silicon 本地轻量包使用临时签名，未公证、未发布。校验目录为 `apps/desktop/release/validation-7675bc3be6/`。应用标识 `com.jihuisoftware.operations.preview`。镜像校验及只读挂载通过，DMG 与 ZIP 中的运行时清单一致。构建目录、镜像及解压副本均通过严格签名校验。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-7675bc3be6-local-arm64.dmg | 477802940 | `09bbcfb86f13f3bf237e562904e5ab8bd7a9f5e5c5c973af10b60f8e879b986c` |
| Operations-Agent-0.5.0-7675bc3be6-local-arm64.zip | 484784155 | `3207974954b077158d08801b86b521eeee31cd04f84b59cfd6ba824104af2a47` |

- [共享图片回归](../../tests/plugins/test_operations_portable_assets.py)在修改前复现两个问题。移除上传主题后，剩余主题尚未同步的共享图片漏备份。恢复后先打开旧副本会丢失撤回信息。此前的 `ef31cfc608` 包也未通过新增的共享图片数量检查。旧备份不含的文件须从原配置重新导出。
- [包内回读](../../evals/operations_platforms/local_workspace_upgrade.py)加 `--shared-assets --interrupt-restore`。分别使用 0.3.0 的 `1992246c0c` 和 0.4.0 的 `13b077351c`，每组八个独立进程。两组都完成建库、升级编辑、回退编辑、再次升级导出、导入中断和重试。先打开未同步主题，两个主题均能读取三张原图，保留撤回编号，全部图片仍须重新授权，未恢复已移除的主题。
- 另两个进程分别由旧包直接导出业务、新包在空配置恢复。核对旧版撤回状态、原有修订编号（如有）、草稿格式、图序、引用和停用状态。两组均通过。全部进程使用临时配置，禁止联网，未启动应用窗口、后台或平台测试。

### 重加自定义网站后只读核对原回复

2027 年 1 月 2 日，基线 `bcc4d17732`，实现 `bc5a78735c`。重新注册网站后，原主题收到同一账号和同一条评论时，可以用新通知核对原指令中批准的回复。要求原指令已经取得发送许可、结果仍不明、来源和评论完全匹配。核对不会采用新草稿，不给网页发送许可。核实后新旧记录同时办结，备份里的原动作由待核对变为已办理。

[后端专项](../../tests/plugins/test_operations_site_reply_recovery.py)覆盖重加网站、换账号位置、新草稿与原批准文本不同、两窗口竞争、接管、原文变化和账号隔离。切换主题再返回的两个场景在开发中复现过旧请求仍被领取和迟到结果仍被确认，修复后均回到待核对。重新发起只读核对后成功，累计一条发送指令和两条核对指令，仅一次扣额、一份许可。[桌面入口](../../apps/desktop/src/plugins/operations/site-reply.test.tsx)断线不自动重试。[合成通知页](../../apps/desktop/src/plugins/operations/site-delivery.test.ts)验证默认 HTTPS 端口等价，www 别名及不同端口拒绝读取，没有输入或点击发送。

本轮独立后端 9 文件 76 项，桌面 20 文件 109 项，项目检查 12 项、TypeScript、改动文件 ESLint 和桌面构建均通过。构建保留 advancedChunks 弃用提醒。跨配置备份没有原始回复正文，仍需人工核对。未运行小红书或混合测试，未使用真实账号或付费服务，未打包。

### 自定义网站每日共享回复额度

2027 年 1 月 2 日，基线 `98699ea3fc`，实现 `ee46b9569a`。基线在双主题配置中更换账号位置并重加同一站点后，已确认、结果不明、未领取三类预留均可超额再次排队，领取后下调额度也能取得超限许可。新版在批准和发放许可前同时检查账号位置和跨注册的实际账号，取两者较高用量，同一条预留只算一次。保留主题限额、共享日期和原费用台账。

[后端专项](../../tests/plugins/test_operations_site_reply_quota.py)共 9 项。并发争用最后一条额度，两个独立连接仅一个成功，最终两条命令、两次扣额和两份许可。另验不同网站、端口、账号隔离，同一位置的额度继续生效，按共享时区跨日恢复。[跨版本专项](../../tests/plugins/test_operations_site_reply_upgrade.py)扩至八个禁网进程，旧插件 `25e7d66863` 回退期间又批准一条未领取的回复。新版重新打开并换位置后共计三次预留、两份许可，第四条被拒绝。[复核界面](../../apps/desktop/src/plugins/operations/site-reply.test.tsx)覆盖额度日期、用量、用满时隐藏批准入口、保留复制和修改草稿后隐藏旧提示。

通过独立后端 8 文件 67 项、桌面 20 文件 104 项、项目检查 12 项、TypeScript、改动文件 ESLint 和桌面构建。构建保留 advancedChunks 弃用提醒。用量限于同一配置，不随业务备份迁移。未运行小红书及混合测试，未操作真实账号、付费服务、跨电脑安装或打包。

### 自定义网站本机回复防重与版本切换

2027 年 1 月 2 日，基线 `2938df9656`，实现 `931884c29e`。基线在移除再添加、换账号位置两种情况下，对已确认和结果不明的原回复均可再次批准。修复后[本机专项](../../tests/plugins/test_operations_site_reply_holds.py)四组重复批准全部拦截，原记录仍各有一条命令、一次扣额和一份许可。不同实际账号或不同原评论仍能单独批准。另验未发许可中止后可重新批准，模拟防重写入失败时许可随事务回滚，成功发放后尚未收到网页结果也无法重复批准。

[跨版本专项](../../tests/plugins/test_operations_site_reply_upgrade.py)在临时配置用六个禁网子进程交替加载本地 Git 版本 `25e7d66863` 和当前插件。首次升级和回退再升级分别拦截旧版已发许可的目标，合计两条不同评论、两次扣额和两份许可。旧版拒绝含新回复记录的备份及已恢复目录，新版重开仍有两条待核对记录。仅验证源码插件，旧版自身缺少这一防重能力。浅检出没有基线时此项会跳过，本轮实际运行通过。

本轮独立后端 7 文件 58 项，桌面 20 文件 102 项，项目检查 12 项、TypeScript 和桌面构建均通过。未运行小红书和混合测试，未操作真实账号、付费服务或外部网站，未重打安装包。打包版切换与真实连续运行仍待验。

### 自定义网站回复跨配置防重

2027 年 1 月 2 日，基线 `be46630da7`，实现 `6b77a1e864`。在本地临时配置使用自定义网站收件、拟稿、复核、逐条批准和领取一次许可。使用合成网页回执，连续两次通过实际 ZIP 备份和恢复流程迁移到独立配置。基线在再次添加同站后，对已确认和结果不明的两种样本均允许新回复排队。新实现对直接确认、结果不明、后续只读查证成功的样本均阻止重复排队，未新增扣费、命令或许可。

[迁移专项](../../tests/plugins/test_operations_inbox_transfer.py)另验站点、账号、评论分别变化时可单独批准，核实未提交后旧确认失效，未领取回复不会重放，清单记录缺失拒绝恢复，迁入后全部回复防重记录丢失拒绝重开。迁入业务暂停，登录、原通知、草稿、轮换顺序、执行名额与租约不迁移。[桌面核对](../../apps/desktop/src/plugins/operations/transfer-checks.test.tsx)验证原评论与迁移记录显示相同编号，查看不触发执行。

本轮通过独立后端 5 文件 49 项、桌面 20 文件 102 项，项目检查 12 项、TypeScript、改动文件 ESLint 和桌面构建。构建保留 advancedChunks 弃用提醒。旧备份无法补算丢失的原目标，需用新版本从原配置重建。未运行小红书及混合测试，未用真实账号或付费服务。旧程序实机回退、打包与跨电脑恢复未验。

### v0.5.0 发行流程离线回归

2027 年 1 月 2 日，基于 `fff5c9998d` 复核此前 13 项失败。正式发行流水线已移除 Windows 构建、通用包和商店任务，多个 Mac 任务依赖同一组安装检查。[任务识别](../../tests/ci/desktop_release_roles.py)现在用实际生成更新清单的命令定位写入任务，同时要求它依赖两种架构的检查。另复现并修正了标签摘要 2 项和下载状态表 5 项对旧任务的依赖。

| 核对范围 | 本机验证 |
| --- | --- |
| [签名门槛](../../tests/ci/test_desktop_release_tag_admission.py) | 对两个架构的正式和提交构建逐项撤掉签名、公证及存储参数，确认在构建前拒绝。只使用占位值，未执行真实签名或公证。 |
| [更新文件](../../tests/ci/test_desktop_bundle_smoke.py) | 在本机回环服务中运行工作流的暂存、取回与双架构检查。分别缺一份清单时拒绝。任一 ZIP 等长替换时校验失败，不写入更新入口。两份均通过后才写入合并清单。 |
| [下载摘要](../../tests/scripts/test_render_builds_binding.py)及[交接回执](../../tests/ci/test_commit_build_staging.py) | 下载和安装检查分开显示。保留 Windows 历史 MSIX、通用包和 App Installer 的文件、身份与完整性校验。旧任务结果不能替代 Mac 检查。 |

本批定向运行 13 个文件，121 项通过。未改发布配置或安装包，未连接线上存储。该结果不覆盖 Windows 实机安装、线上更新、全部发行工作流或暂停中的平台窗口升级演练。

### v0.5.0 本地业务导入中断恢复

2027 年 1 月 2 日，以干净提交 `ef31cfc6088fa9191f6020619f1b9eadcddc3259` 构建 Apple Silicon 轻量包。应用标识 `com.jihuisoftware.operations.preview`，临时签名，未公证、未发布。在 `apps/desktop/release/validation-ef31cfc608/` 可执行 `shasum -a 256 -c SHA256SUMS`。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-ef31cfc608-local-arm64.dmg | 478007662 | `d01cdef3de57a29460abc654d4dfa9542d2b1440f30389e5edb57314b14121aa` |
| Operations-Agent-0.5.0-ef31cfc608-local-arm64.zip | 484773716 | `018d03a1d49bd9948851d6a96536d0f7188ba4761d46e4a629756606d46c8249` |

- [包内演练](../../evals/operations_platforms/local_workspace_upgrade.py)加 `--interrupt-restore`，分别从 0.3.0 的 `1992246c0c` 和 0.4.0 的 `13b077351c` 开始。每组建库、升级、回退、再升级、写入首张配图后强制退出、重开恢复，共六个进程。重试前不存在半份业务，重试后两个主题各有一份登记库，暂存目录已收回，图序、正文、引用、版本和停用状态均通过核对。
- [文件故障回归](../../tests/plugins/test_operations_restore_files.py)覆盖硬链接、强制走复制分支、并发导入、末项冲突、预检后改文、原件与参考图并存和外部替换。无硬链接分支通过注入不支持硬链接的错误验证，未在独立 exFAT 或 Windows 主机验收。中断测试针对进程退出，不覆盖断电或磁盘物理损坏。
- 镜像、只读挂载、版本及清单、解压后的文件恢复模块和三个版本应用签名检查通过。本轮未启动桌面窗口、网关或平台测试。

### v0.5.0 纯本地草稿升级与回退

2027 年 1 月 2 日，以干净提交 `08d1bfaa491ebf0033b6fd0b1a95c8c19fdd274a` 生成 Apple Silicon 本地轻量包。应用标识 `com.jihuisoftware.operations.preview`，临时签名，未公证、未发布。进入 `apps/desktop/release/validation-08d1bfaa49/` 运行 `shasum -a 256 -c SHA256SUMS` 可复核。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-08d1bfaa49-local-arm64.dmg | 477935996 | `28e3841db21d452ff7ffaa40c09ce1deff052dac23155497d772bc56203c2c03` |
| Operations-Agent-0.5.0-08d1bfaa49-local-arm64.zip | 484768391 | `51ba7407e39ed9b462d9109b6b109c170d30cbcd0771fbf50ee549282f0c59fc` |

- DMG 通过校验与只读挂载，签名、版本与内嵌清单通过。ZIP 解压副本的运行时提交、校验模块与签名通过，回读后复核三个版本的应用签名通过。
- [两组独立演练](../../evals/operations_platforms/local_workspace_upgrade.py)分别从 0.3.0 的 `1992246c0c` 和 0.4.0 的 `13b077351c` 开始。每组五个包内进程依次建库、升级编辑、回退编辑、再升级导出、换配置恢复。两个主题使用同名同编号工作稿及相反图序，检查格式、来源、图片摘要、编辑请求防重与权限关闭。恢复前拒绝主题错位的备份，原件恢复后没有自动送审或执行命令。
- 本轮不启动桌面窗口或后台，不运行平台测试。上次窗口升级中断、发行流程测试失败和正式候选长测仍单列待验。

### v0.5.0 本地轻量预览

2027 年 1 月 1 日，独立干净副本 `a6fe4abe6a7969f8b7dcaa8b968574b19022a619`，Apple Silicon，应用标识 `com.jihuisoftware.operations.preview`，临时签名，未经 Apple 公证。未推送或发布。进入 `apps/desktop/release/validation-a6fe4abe6a/`，可用 `shasum -a 256 -c SHA256SUMS` 核对本机文件。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.5.0-a6fe4abe6a-local-arm64.dmg | 478007133 | `51df4d9617c671694edac143a9fba32d3387f8a5ce058877c86542646662d51e` |
| Operations-Agent-0.5.0-a6fe4abe6a-local-arm64.zip | 484766152 | `60758b97ff5c8992b3649f815d08d19a38dc3d5390371c7c7cc44b509c9c837e` |

- 镜像校验、只读挂载、包内清单比对、构建目录及 DMG 和 ZIP 应用严格签名检查通过。解压副本在临时配置下通过依赖导入、离线后台就绪与停止检查。
- [窗口演练](../../evals/operations_platforms/package-window.mjs)已适配拆分后的今日日程、业务设置及每周复盘。原版 `1992246c0c` 与新版窗口先后打开同一隔离业务，新版通过平台入口与工作草稿引用核对。随后[页面变化暂停检查](../../evals/operations_platforms/upgrade_layout.py)未通过，尚未完成回退和再次升级。2027 年 1 月 2 日暂停小红书相关测试。
- 本轮 18 个测试文件中 128 项通过、14 项跳过、13 项失败。三个旧发行流程测试文件在远端基线 `f0913d7538` 的独立副本复现同名 13 项失败，涉及 Windows 构建及通用包任务缺失、Mac 更新发布任务识别不唯一。没有调整旧工作流、放宽签名要求或取消失败用例。

### v0.4.0 分时搜索与手机试稿迁移

独立工作副本 `13b077351c94604c590e6269f52b393208c4fe1c` 离线构建 Apple Silicon 轻量包。应用标识 `com.jihuisoftware.operations.preview`，临时签名，未经 Apple 公证。仅本机留存。进入 `apps/desktop/release/validation-13b077351c/` 后执行 `shasum -a 256 -c SHA256SUMS` 可核对四份文件。两个 Android 测试应用沿用上一轮相同的文件。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.4.0-13b077351c-local-arm64.dmg | 473580621 | `95ba01f12180273e2e148197b69ca78fd6da92d9bf8514c551a7a16bf71c65c6` |
| Operations-Agent-0.4.0-13b077351c-local-arm64.zip | 480157465 | `6ca5dd3b0f40011a8661087bdf16efa93f3ab9ce9b7d7a1b4ef9100808d25417` |
| share.apk | 29089 | `aad4965f6e70f2b328b05eb393672169d840d875027ef0853938268e3104a556` |
| composer.apk | 8609 | `07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89` |

- DMG 镜像、应用签名、包内依赖及临时网关启停检查通过。[窗口升级演练](../../evals/operations_platforms/package_upgrade.py)在同一份隔离数据上交替启动原版 `1992246c0c` 与新版四次，完成升级、回退和再次升级，默认流程及 18 个附加场景通过。
- [分时搜索](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)在实际窗口合成站点完成 16 次本地文档请求。两个相邻整分钟各发出一次搜索，第二次替换结果并识别一条新增。核对网址时没有提前访问第一轮文章。单独确认打开、丢弃预览、重新预览再保存，得到一条资料、一次资料计数和零写入许可。v0.3.0 后台回读相同编号和正文后，新版复核预约明细与资料观察次数通过。
- 另一轮栏目教学首次在添加平台时等满 15 秒，窗口仍显示「正在添加」。使用新的临时目录、相同程序和时限复测通过，原因待查。复测共 17 次本地文档请求，加载超时、空结果、重复内容未计入通过次数。署名或日期冲突后保留差异，完整复核才恢复读数。改版后恢复为版本 3，验证清零。
- [已登记手机试稿迁移](../../evals/operations_platforms/reported_handoff_move.py)分别使用三份预览包内的真实后台。新版导出后，`3e7c0b0f8e` 可恢复并再次导出，`c434aef98d` 拒绝格式 5，未留下部分业务。回到新版，各保留一条已登记记录，无法再次交付同文稿。使用合成的试稿和登记信息，未连接手机或发帖。

以上为本机演练，未覆盖安装、跨机器恢复、真实手机和账号、正式签名公证或候选版本连续七天运行。

### v0.4.0 栏目教学与手机文章预览

构建提交 `3e7c0b0f8e7a8843771e1d965288fc9059a08d88`。独立工作副本，Apple Silicon 轻量版，应用标识 `com.jihuisoftware.operations.preview`。临时签名，未经 Apple 公证。仅在本机留存，未覆盖安装或对外发布。在 `apps/desktop/release/validation-3e7c0b0f8e/` 执行 `shasum -a 256 -c SHA256SUMS` 可复核以下四个文件。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.4.0-3e7c0b0f8e-local-arm64.dmg | 473192658 | `d66303fe88458228286b28a25c3bed000ba1b0131f623c9b97e5b5bbddce6806` |
| Operations-Agent-0.4.0-3e7c0b0f8e-local-arm64.zip | 479988130 | `9817024d1b76bf3c60848543905f0c14a56f494060c2720a43cf91593ccee229` |
| share.apk | 29089 | `aad4965f6e70f2b328b05eb393672169d840d875027ef0853938268e3104a556` |
| composer.apk | 8609 | `07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89` |

- DMG 镜像校验和包内依赖、网关启停通过。构建目录、ZIP 解压副本和原版应用退出后均再次严格验签。两份 Android 应用仅限本地测试，收件版本为 10，试稿箱接收合成试稿。
- [包内网站教学](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)覆盖普通语言目录和栏目两条路径，每轮 17 次本地文档请求。重复、空结果和持续加载都未通过试跑。两次独立成功后可核对四个作品编号。正文教学、确认入库及试稿署名和日期核对通过。改版时暂停，版本 1 作为版本 3 恢复，验证进度清零。
- [包内手机文章](../../evals/operations_platforms/android-lab/README.md#用打包版桌面核对手机文章)先在桌面完成栏目教学和资料保存，重启后接收模拟器的同编号论坛文章。路径不符时断开，重连后重新确认 APK。两次核对同一社区分享只保留一条手机记录、一份原文、一次资料扣费，无写入许可。v0.3.0 运行时读取同一资料编号和正文后，新运行时仍能查到关联和验证进度。
- 已核对手机改写后的回复及一次只读查询，正常和中断试稿交接在重启后均无重发。另用原版 `1992246c0c` 与本次应用交替启动四次，通过默认及 18 项附加场景。窗口演练等已有账号占用自然释放后退出。未验证占用期间强制退出的恢复时间。

使用本机临时配置、隔离网页和 Android 11 模拟器，USB 枚举、系统确认、输入与焦点由脚本提供。真实手机、无线环境、真实账号、另一台电脑上的安装与恢复、正式签名及候选版本长测仍待验收。

### v0.4.0 手机回复联测预览

本地预览构建 `061d005e671a09265da04e121cdeec7e687ab126`。在独立干净副本使用 `--variant bundled --compact` 构建 Apple Silicon 包，应用标识 `com.jihuisoftware.operations.preview`。使用临时签名，未经 Apple 公证。未推送或公开发布。

四个文件和校验清单位于 `apps/desktop/release/validation-061d005e67/`，进入该目录执行 `shasum -a 256 -c SHA256SUMS`。收件应用为第 9 版，试稿箱仅用于离线演练。两份 APK 都使用本地测试签名。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.4.0-061d005e67-local-arm64.dmg | 473196733 | `53b5cfb5e3b44ca7dace3c6a41e71fa0dc947d8ef00e50b417c2e291f93983d9` |
| Operations-Agent-0.4.0-061d005e67-local-arm64.zip | 479954953 | `92c38862930c4eefd188f25057a8dcbf82b11db1ea03bb199786f223277b05fb` |
| share.apk | 29089 | `b02a64cd166674200dfcbd1358d8607c9f6b11d9cc29a4aa5a50c710a095e47e` |
| composer.apk | 8609 | `07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89` |

- DMG 镜像及四份文件的摘要已复核。构建目录与 ZIP 解压应用的版本、提交和严格签名检查通过，退出后再次验签。包内依赖和隔离网关启停正常。
- [桌面窗口与手机回复](../../evals/operations_platforms/android-lab/README.md#用打包版桌面核对手机回复)经过收件、审核、接手、预览、显示回执及网页只读核对。一次传送，一次原通知读取，零写许可和零回复扣次。重开应用，原通知保持办结，网页与手机来源均可见，无重复执行。独立的包内解释器再次核对了实际存储。
- [人工交接试稿](../../evals/operations_platforms/android-lab/README.md#在-mac-测试包中交接人工试稿)正常和中断两轮均重开同一临时业务。正常轮仅一次传送并登记，丢失写入的一轮保留待核对。两轮重启均未重发。
- [网页学习](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)完成 17 次离线页面访问，核对试运营读数、延迟加载、改版冻结及版本回退。确认入库一条，采集扣一次。另与原版 `1992246c0c` 包交替启动四次，默认流程与 18 项附加场景通过，包括迁移中未登记结果的手机样稿。

真实运行打包窗口、包内后台与 Android 11 模拟器应用。输入、网页、USB 枚举、系统确认、焦点和 APK 选择为测试条件。未验证真实平台、物理设备、系统覆盖安装或正式分发。早期长测快照不覆盖此构建。

### v0.4.0 手机交接与网页复核预览

上一份本机构建 `c434aef98d4133d78c41224ec47c1657a7671686` 保留预览版标识和版本号。Apple Silicon 轻量包含本地后台，使用临时签名，未经 Apple 公证。DMG 镜像校验通过，构建目录和 ZIP 解压应用的版本、提交及严格签名均在本机核对，退出后再次验签通过。可在 `apps/desktop/release/validation-c434aef98d/` 执行 `shasum -a 256 -c SHA256SUMS`。没有更新公开下载或覆盖安装。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.4.0-c434aef98d-local-arm64.dmg | 473082193 | `0c84cdab6a5bf45af9b47cbc309c27d5a4140dbcda788b75d66d26a76ede39b4` |
| Operations-Agent-0.4.0-c434aef98d-local-arm64.zip | 479913321 | `668d5c33de3abff1d69722db9338901c0612254e3f2a8f805cb1842f12ad3569` |
| share.apk | 29089 | `999e45a74abb93fca0f5beaa370073afb2fe3e34174dcf9638025ed648b6f1bb` |
| composer.apk | 8609 | `07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

- [包内试稿交接](../../evals/operations_platforms/android-lab/README.md#在-mac-测试包中交接人工试稿)在 Android 11 模拟器上运行两轮，每轮各重开一次桌面。取消时没有交接记录。正常交接在电脑记录待核对后才写入一次，离线试稿箱核对文字一致，登记后重启仍能看到原记录。另一轮在待核对记录落盘后模拟断线，手机写入零次，重启后只显示待核对。四次退出后独立进程均未发现外部动作、提交许可或经营读数。
- 同一测试包另跑两台模拟器的教学场。停止共享的一轮存卡零次，正常的一轮只保存一次。使用真实打包窗口、包内服务、临时数据库和模拟器应用，USB 枚举、窗口焦点、系统确认及本地 APK 选择由测试驱动提供。没有连接真机或商业平台。
- [包内网站教学](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)组合慢加载、改版回退和试运营核对。17 次本地页面访问，署名和日期不同后读数暂停，仅核对文字不会恢复，完整复核一致后恢复一条读数，旧周判断保持停用。另经独立确认保存一份资料，扣一次采集额度，零外发许可。
- 与原版 `1992246c0c` 交替启动四次，默认及 17 项附加场景通过，含旧版争议指标防护与格式 4 的隔离恢复。与 `9441363579` 的编号迁移、旧版撤回及新版窗口再次撤回通过。未验证跨电脑安装、系统重启、真实账号授权或正式发行。

### v0.4.0 本地预览

构建提交 `9e50be89fe`。在独立的干净副本使用项目构建器的 `--variant bundled --compact` 模式，复用已核验工具缓存。Apple Silicon 应用标识仍为 `com.jihuisoftware.operations.preview`。实际应用和 ZIP 解压副本的版本均为 0.4.0，运行时清单指向同一提交。DMG 校验及应用运行前后的严格签名校验通过。临时签名、未经 Apple 公证，仅保留在本机，没有覆盖安装或更新公开下载。

本机在 `apps/desktop/release/validation-9e50be89fe/` 执行 `shasum -a 256 -c SHA256SUMS`。Android 收件沿用已测第 6 版，教学场沿用上一批测试包。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.4.0-9e50be89fe-local-arm64.dmg | 472920071 | `c03c3244820e57ea6ac623e1b24b16593e81160f5866ba739a1cbaeb18a91c43` |
| Operations-Agent-0.4.0-9e50be89fe-local-arm64.zip | 479833481 | `9a94c502c7135cd6f3e9a62c8e9caab9b0f28c1affea1106162b922658911555` |
| share.apk | 24993 | `39d64fd958dd892ce1911a50201d44f8d1d537d9ce083bc7bac6034d462ec442` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

- [包内教学](../../evals/operations_platforms/README.md#在-mac-安装包内完成网站教学)在构建目录运行普通教学，14 次本地页面访问。ZIP 副本另测延迟加载和改版回退，17 次访问。五次试跑中两次有效，重复、空结果、一直在加载各一次。两轮各入库一篇正文、扣一次资料额度，零写入许可。页面改版后恢复历史步骤，验证进度回到零。
- [版本交替演练](../../evals/operations_platforms/package_upgrade.py)用源码和实际测试包各跑一次。包内使用 `1992246c0c` 和本版交替启动四次，覆盖原有 15 项附加场景和发布、评论页面改版暂停。两次升级、一次回退，未重新派发未决动作。另与 `9441363579` 验证[线索编号及撤回](../../evals/operations_platforms/comment-upgrade.py)，旧版撤回缺编号线索后新版人工对照清理，另两条来源可分别撤回。
- 本地启动和测试使用独立临时配置、合成账号和站点。没有使用真实手机、付费模型、真实平台或系统级覆盖安装。连续运行仍在早期快照上进行。另有旧版发布工作流测试 10 项失败，在改版本前的 `1100c8cb88` 上同样复现，尚未通过完整发行验收。

### 手机存卡复核和传输恢复

干净克隆 `67c05c64ce` 构建的 Apple Silicon 轻量包仍显示 0.3.0，临时签名，未经 Apple 公证。本机 `apps/desktop/release/validation-67c05c64ce/` 可运行 `shasum -a 256 -c SHA256SUMS` 核对四份文件，两个 Android 测试 APK 沿用上批。未覆盖本机安装或更新公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-67c05c64ce-local-arm64.dmg | 473203413 | `6b9701267b41a311be4ce53aab101553ea164751e1c273e3412b5e0fc49cf209` |
| Operations-Agent-0.3.0-67c05c64ce-local-arm64.zip | 479697770 | `e6f84c2bc0296c6aaa5eb653957191140a34d25f801bb53695fc4e596db7aef0` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

与 `62a9439f58` 交替启动四次，验证[原图传输记录迁移](../../evals/operations_platforms/README.md#手机原图传输记录迁移)。旧版在收到合成图片后丢失响应。升级后的三个只读结果分别为临时文件、成品缺失和内容不符，待核对标记保留。回退旧版后找到对应原图，返回新版又核对成品缺失和原图一致。整轮一个原图写入请求、六次检查，全部使用同一路径编号。用户点击由 Playwright 执行，焦点、系统确认和 ADB 响应均为测试输入。未使用真实手机。

镜像、构建目录和 ZIP 解压应用严格签名、各包退出后的签名与文件摘要检查通过。原版 `1992246c0c` 与新版交替启动 4 次，默认及 15 个附加场景通过。与 `9441363579` 交替读写评论并在新版窗口单独撤回。两次包内网站教学分别核对 14 和 16 次访问，均只有一份正文、一次扣次和零写入许可，改版后恢复的历史规则需要重新验证。

### 首次连接与包内网页教学

干净克隆 `62a9439f58` 的 Apple Silicon 轻量测试包仍显示 0.3.0，临时签名，未经 Apple 公证。文件留存在本机 `apps/desktop/release/validation-62a9439f58/`，可运行 `shasum -a 256 -c SHA256SUMS` 复核。两份 Android 测试 APK 保持不变。没有更改公开下载。

| 文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| Operations-Agent-0.3.0-62a9439f58-local-arm64.dmg | 473173502 | `cc4174e044acd10b9ff3de18c45f2740589989417970001c4b91ee81747f9676` |
| Operations-Agent-0.3.0-62a9439f58-local-arm64.zip | 479700943 | `5086c1ae0f4436bbb31198cf4b445eaba93aa4d082c38fc5d6bb4905bc2acc74` |
| share.apk | 16801 | `7fbc5bac6205c8385b7224721fdeb7be1c127ed0330d37176bb243fbc1d35461` |
| lesson.apk | 16801 | `7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e` |

在全新配置的真实 Electron 窗口添加网站，发现搜索框，确认搜索步骤，四次试跑分别得到首次成功、相同结果、空结果和第二次成功。单次搜索得到四条公开链接。示范一篇正文后用另两篇试跑，第四篇预览后丢弃，再次预览并确认保存。检查全部 14 次模拟站点访问，退出后独立进程读到一份正文、一次资料扣次、零外部动作和零写入许可。

另用新配置重跑并在入库后模拟网站改版。16 次访问中额外两次为返回搜索页、访问改版结果。旧规则冻结。重新示范为版本 2，再把曾验证的版本 1 恢复为版本 3。新版本试跑进度为 0/2，未继承正文权限。已保存原文和原扣次保留。网页响应来自应用临时分区的受控页面，文章链接选择由夹具模拟用户操作，未测试线上平台。

镜像校验、打包目录、ZIP 解压应用与退出后签名及摘要复核均通过。同一构建还通过两套跨版本演练。原版 `1992246c0c` 与新版交替启动四次，核对默认和 15 个附加场景。与编号前的 `9441363579` 交替读写，最后在新版窗口撤回一条指定手机来源，独立进程确认其余两条线索保留。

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

固定快照 `04937d21fd` 在 12 月 21 日 05:08:52（北京时间）记录 86,606 秒连续样本、8,655 次完成的读取、25,965 次轮询。相邻轮次最大间隔 11.061 秒，轮询 P95 为 118.551 毫秒，排队 P95 为 138.767 毫秒。此时报告仍为 `incomplete`。完整业务库、日报与预算对账在结束后执行。数据不覆盖后续改动和新打包版本。

- [后端与桌面交接](../handoffs/2026-12-19-operations-v1.md)按批次列出提交、回归范围和回退条件。同窗口多手机批次覆盖 161 个后端及验收文件的 1,361 项和 111 个桌面相关文件的 1,024 项。打包工具单测此前另有 43 项通过和 2 项非本机平台跳过。
- [隔离运行与对账](../../evals/operations_platforms/README.md)给出浏览器、USB、Wi-Fi、预算、迁移、异常回执和持续运行的复现步骤。快照 `04937d21fd` 自北京时间 12 月 20 日 05:05:26 开始，12 月 23 日 13:51:36 已失败。日志保留 29,052 个成功轮次、290,733.98 秒。最后一个时间差触发唤醒保护，原回滚文件已缺失，`--report` 返回 `failed` 且退出码 2。该次不满足 168 小时，不能续算。候选版需使用独立目录重新验收。
- [动作统计](../../plugins/operations/execution/quality.py)按已领取动作计算确认率，[通知统计](../../plugins/operations/execution/notification_quality.py)按已批准并发起执行的步骤归因。[到期排期](../../plugins/operations/execution/publication_due.py)另按小红书图文原定发布日期统计全部到期和已入队两个分母，包含离线未领取和到期后取消。安全拦截与接管信号单列。已用[四进程演练](../../evals/operations_platforms/upgrade_probe.py)验证旧插件取消排期、再升级后原到期记录保留且无重复派发。历史上被旧版覆盖的排期无法补录。目前不能用入队代替所有平台的执行条件判断，仍需其他动作的到期记录和真实试点才能验收 95% 目标。出现重复提交、越权或跨配置泄露时应停止受影响能力，保存原始凭据并人工核对。
- [跨日清单](../../tests/plugins/test_operations_carryover.py)核对同一时刻不同时区、相同动作编号、多页结果、隐私、手工办结及发布核验口径。[桌面测试](../../apps/desktop/src/plugins/operations/attention-page.test.tsx)检查按主题打开原动作、私信专用入口与拒绝错主题结果。未接入真实站点。
- [桌面提醒](../../tests/plugins/test_operations_carryover_notices.py)覆盖运营时段、人工接管、双窗口竞争、超时重领、旧窗口迟到回执、普通通知优先和写入异常。[跨版演练](../../evals/operations_platforms/carryover_rollback.py)从旧库升级，退回旧版办结一条，再升级查余量，重启后检查去重，跨日后再次回退办结剩余记录。八步均在独立目录离线执行。
- [跨日通知](../../tests/plugins/test_operations_carryover_inbox.py)核对网站登记跨时区、同一通知多步骤、核对中、明确未执行后重试、不同主题和账号、调试记录、混合提醒及断线重领。用 SQLite 虚拟机执行步数检查加入 5,000 条办结消息和 5,000 条历史命令后仍按待核对项查询。[桌面清单](../../apps/desktop/src/plugins/operations/carryover-inbox.test.tsx)核对独立游标、错平台拒绝和原消息跳转。[七进程演练](../../evals/operations_platforms/carryover_inbox_rollback.py)覆盖回退、重启、下一运营日和旧版办结后的去重。
- [跨日网页草稿](../../tests/plugins/test_operations_carryover_drafts.py)核对时区、读回期限、登录变化、其他主题、旧窗口协议和提醒。仅在最近核对过的在线账号下显示。[核对与撤销](../../tests/plugins/test_operations_web_draft_reviews.py)拒绝过期、重放、换号、失去接管和证据变化。即使公开文字匹配，原填写仍须人工核实。
- [桌面联动](../../apps/desktop/src/plugins/operations/carryover-drafts.test.tsx)从清单打开原站点，核对和撤销后刷新数量，确认换主题、重复站点和回执丢失均不误操作。[离线 Chrome 和跨版本演练](../../evals/operations_platforms/README.md#网页草稿跨日核对)核对内容重置、换号和替换输入框后的异常，覆盖历史规则清除、重新升级和业务迁移。尚未在真实账号上验证。
- [人工核对并发](../../tests/plugins/test_operations_action_revisions.py)验证同编号跨主题、状态未变但核对证据更新、其他窗口补充结论、排队记录变化及同一版本重复重试。[桌面验证](../../apps/desktop/src/plugins/operations/action-revision.test.tsx)覆盖说明清空、确认后使用新版本及返回缺失时停机。旧客户端省略版本字段时不具备此项防护。
- [普通与快速开发流程](../../tests/devtools/test_operations_pipeline_http.py)使用隔离配置、私有 HTTP、模拟执行窗口和模型响应。实际加载设计插件，从授权图片生成封面，核对审核后的稿件版本、图片顺序与内容摘要。评论必须先读同账号的原帖，任务页与互动库的动作版本一致。[选定步骤](../../tests/devtools/test_operations_selection.py)覆盖读帖时失去登录后零评论提案、零互动命令与零写许可。此处不计真实平台和付费模型的成功率。
- 新一轮真实验收需另记平台、客户端版本、设备与系统版本、业务范围、审批依据、动作与尝试编号、许可、终端实际接收次数、回执、扣费、核对时延和回滚结果。仅保存脱敏证据，不能将模拟服务接收数标为真实平台回执。

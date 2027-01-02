# v0.5.0 增量架构审计与验收计划

2026-12-26，审计区间 `handoff-v0.4.0` 至 `d8fbced0de`。25 次提交（含 5 次合并），283 个文件。延续[原设计](04-delivery.md)，本期只维护桌面和运营插件。手机端保留现有实现并暂停开发。公开下载与开发版本分别记录。

## 实际依赖

```mermaid
flowchart TD
  UI[桌面计划和人工审批] --> Jobs[快速启动和调度]
  Jobs --> Work[主题工作流]
  Work --> Collect[采集会话]
  Collect --> Sources[原始资料和整理记录]
  Sources --> Topics[选题会话]
  Topics --> Write[写作会话]
  Train[写作训练与文章评分] --> Memory[偏好和可撤回的经验]
  Memory --> Write
  Train --> Review[稿件审核]
  Write --> Cover[配图与封面设计]
  Cover --> Review
  Review --> Permit[账号租约和提交许可]
  Permit --> Desktop[桌面网页执行器]
  Desktop --> Check[提交结果与只读核对]
  Check --> Data[经营样本与日报]
  Data --> Plan[决策会话]
  Collect --> Turns[按任务保存本地会话回执]
  Topics --> Turns
  Plan --> Turns
  Write --> Turns
  Turns --> Spend[核对工具、轮次与用量]
  Sources --> Plan
  Plan --> Adjust[调整建议与证据复核]
  Adjust --> Jobs
  Site[用户添加的网站] --> Teach[只读示范与两次验证]
  Teach --> Sources
  Teach --> Preview[核对接收范围并预览本页评论]
  Preview --> Inbox[确认后进入人工消息列表]
  Inbox --> Handle[人工接手和本地办结]
  Assist[混合定位与网页经验] --> Desktop
```

图中为数据依赖。训练稿转审、网页原文保存和任务调整各有独立确认或条件检查。已学会定位控件不代表可提交。现有调度、工作流、领域会话和宿主执行器已经分工，后续整合优先复用现有服务，不在核心开放委派或额外工具。

## 能力与验收矩阵

| 阶段与状态 | 现有实现及边界 | 下一项可复核验收 |
| --- | --- | --- |
| 0.4.1 稳定性，已做本机回归 | [入口](../../plugins/operations/quick_start.py)、[批次](../../plugins/operations/manual.py)、[桌面在线条件](../../plugins/operations/worker_heartbeat.py)与[封面](../../plugins/operations/designer_workflow.py)分别判定是否可执行。合并后快速启动的图片输入、模拟评论和窗口心跳已分别回归。[开发版整链路](../../tests/devtools/test_operations_pipeline_http.py)覆盖登录观察、原帖读取、封面渲染与人工批准后核对提交内容，详见[交接](../handoffs/2026-12-26-operations-v050.md) | 继续验证升级回退和整批中断恢复。开发快照隔离短测已完成，候选版本须重新计时 |
| 0.4.2 会话整合，部分实现 | [采集](../../plugins/operations/collection_agent.py)、[选题](../../plugins/operations/topic_agent.py)、[决策](../../plugins/operations/planning/agent.py)与[写作](../../plugins/operations/writing_agent.py)共用[回执](../../plugins/operations/agent_receipts.py)，保留各自工具白名单和迭代限制 | [离线批次](../../tests/plugins/test_operations_turn_receipts.py)已验证采集到成稿和日报的费用归属、提纲修正、历史前缀与重复执行，另验决策权限。后续核对长时间中断、旧版本恢复及服务商真实用量 |
| 0.4.3 成本，部分实现 | [预算](../../plugins/operations/model_budget.py)将 research 与调试排除在日常额度外，[用量台账](../../plugins/operations/model_budget_ledger.py)记录豁免。[单轮请求保护](../../plugins/operations/collection_settings.py)独立保存。总览按用途核对 Token、费用和缓存，[最近执行](../../plugins/operations/run_receipts.py)按单次任务、手动批次和同日同版计划核对消耗 | 已支持[同类步骤跨批次比较](../../plugins/operations/run_comparison.py)，并保留[原批次产出及评分](../../plugins/operations/run_outputs.py)。[长文修订离线对照](../../evals/operations_platforms/organization_pair.py)的 8 个样本均完整整理，包含整篇复用后再次修改，请求从 28 次降至 21 次。[分批变化的 13 版对照](../../evals/operations_platforms/organization_batch_pair.py)在本轮优化前后均完成，逐段结果与写作依据相同，请求从 55 次降至 42 次。按 2027-01-01 范围保留额度、费用保护和用量记录，暂缓节省优化，取消节省率验收指标 |
| 0.4.4 网页学习，部分实现 | [搜索与正文规则](../../plugins/operations/search_lessons.py)按站点和主题验证。[混合助手](../../plugins/operations/web_automation.py)和[操作记录](../../plugins/operations/web_activity.py)使用任务范围内的候选，[恢复](../../apps/desktop/src/plugins/operations/web-automation/recovery.ts)仅允许受控步骤 | [网页草稿](../../plugins/operations/web_draft_transfer.py)已支持[首页入口查找](../../apps/desktop/src/plugins/operations/web-automation/draft-entries.tsx)和[新建路径示范](../../apps/desktop/src/plugins/operations/web-automation/draft-route.ts)，支持[按标签识别非标准字段](../../apps/desktop/src/plugins/operations/web-automation/draft-fields.ts)，可[逐框定位](../../apps/desktop/src/plugins/operations/web-automation/draft-locate.test.tsx)并核对字段变化，在原生多行文本框与纯文本编辑区完成示范、回退、[按标题查找较早的公开草稿](../../plugins/operations/web_draft_lookup.py)、单次确认填写和读回。原编辑页或评论列表消失后可在同站普通页[选择历史版式并重新验证](../../plugins/operations/web_lesson_versions.py)，也可[停用或删除规则](../../apps/desktop/src/plugins/operations/web-automation/lesson-library.tsx)，按当前账号[核对历史填写](../../plugins/operations/web_draft_history.py)。已验证[重绘后核对](../../evals/operations_platforms/draft-lesson.mjs)、迁移防重和[公开页面比对](../../plugins/operations/web_draft_checks.py)。当作品尚未出现在搜索结果中，可在已验证的版式下[核对本人已打开的公开页](../../plugins/operations/web_draft_public.py)，不加入资料库。合成文章由演练独立提供，不能证明平台收录。[评论通知](../../plugins/operations/web_notification_lessons.py)已支持[可视化分栏纠错](../../apps/desktop/src/plugins/operations/web-automation/notification-regions.ts)、前台教学、独立验证、单次确认收件及[改版后的停用与删除](../../plugins/operations/web_notification_library.py)，回退到旧插件已验证。[单条回复草稿](../../plugins/operations/site_reply_agent.py)由用户发起，支持按条补充事实、复核和复制，人工接手会中止在途拟稿。[本站答复](../../plugins/operations/site_answers.py)可手动记住、限期复用和撤回，按站内账号、主题和问题精确匹配。从新收件可[回到原栏目核对原评论](../../plugins/operations/site_comment_origin.py)，确认编号和文字后标出目标，复制时另行核对。未支持自动回复或任意列表。待核对真实平台自动保存、受控编辑器及跨站点的提交结果。已开始提交的动作只能核对，任意网站写入未验 |
| 0.4.5 生产，部分实现 | [写作训练](../../plugins/operations/training/service.py)与[训练记忆](../../plugins/operations/training/memory.py)、[文章评分](../../plugins/operations/article_scores.py)及[独立送审](../../plugins/operations/training/submission.py)接入。[候选试写](../../plugins/operations/training/proposals.py)支持按原引用复核选材并带入训练，正式选题不变。[跨页选材](../../plugins/operations/training/selections.py)能把核对过的公开资料带入训练和独立送审，保留原稿。[网站试写](../../plugins/operations/training/sites.py)已按站点账号、用途与两次验证一致的输入限制隔离。[网页候选](../../plugins/operations/training/web_candidates.py)需用户单独选定、核对来源并在网页再确认，已核验同文回执归属。评论与通知另走[通知审核](../../plugins/operations/message_review.py) | [审核来源复核](../../plugins/operations/publication_sources.py)已接入训练选材、写稿、排期及提交。[正文修复后重新送审](../../plugins/operations/source_refresh.py)已在本机核对配图、重启与回执中断。[引用历史](../../plugins/operations/portable_citations.py)已验证跨配置恢复和旧版拒绝。[评论防重和旧回执识别](../../plugins/operations/execution/comment_receipts.py)已做本地演练。真实平台版式与更多平台适配仍待验证 |
| 0.4.6 经营，部分实现 | [证据](../../plugins/operations/planning/evidence.py)和[指标](../../plugins/operations/planning/readings.py)进入计划。[单日试验](../../plugins/operations/experiment_assignment.py)可在任务开始前撤回。[日报经验](../../plugins/operations/learning/daily_comparisons.py)按主题和口径防重，补录后暂停原判断并允许人工重新核对 | 已支持[升级时重新核对旧版补录](../../plugins/operations/learning/metric_recovery.py)，覆盖日报经验、三期试验、周判断和经营重点。[跨版本重新出报](../../evals/operations_platforms/metric_rollback.py)已验证同口径防重及删除决定。[决策依据](../../plugins/operations/planning/guidance.py)在请求前、工具读取前后和保存时重新核对经营目标、跨期试验、周判断和本轮引用的经验。[作品反馈](../../plugins/operations/topic_feedback.py)可从原作和公开读数选择后续选题方向，支持撤回和在途停用，旧版不能自动读取依赖反馈的候选。[原稿登记](../../plugins/operations/publication_measurements.py)支持从已核实的发布记录补录公开指标，同日更正和回退后核对已在本机验证。[本周指标复盘](../../plugins/operations/weekly_measurements.py)可按经营目标列出缺失与冲突，旧版补录可刷新计划。[经营判断](../../plugins/operations/weekly_decisions.py)可核对引用、撤回并停止在途改排，已验证回退到旧版不再采用原建议。[发布周历史](../../plugins/operations/weekly_measurements.py)已验证按原周口径补录、跨周采样及原作归属。[按主题批量登记](../../plugins/operations/measurement_batch.py)已覆盖本周、上周、预览、并发、整批回滚和断线核对。[采样明细](../../plugins/operations/measurement_evidence.py)支持逐条核对同刻冲突、许可前数据和实际补采，保留原读数。真实转化及付费模型账单尚无证据 |
| 0.4.7 持续运行，未通过 | [调度](../../plugins/operations/workspace_runtime.py)依赖心跳和唤醒检测。[日结恢复](../../plugins/operations/daily_close.py)已验证独立主题补报、流程依赖、人工取消和按原快照核对。[单主题故障隔离](../../plugins/operations/dispatch_status.py)已验证写入失败、并发请求与恢复后只核对原评论。[账号轮询](../../plugins/operations/workspace_broker.py)遇单主题刷新失败时仍返回其他主题已领取的任务，保留已有账号占用。[多库占用](../../tests/plugins/test_operations_poll_locks.py)已用真实 SQLite 锁验证七个主题繁忙时的轮转、共享库繁忙时停止领取和解锁恢复。[跨日待核对](../../plugins/operations/execution/carryover.py)按主题当地日期汇总未决发布与互动。[网页草稿](../../plugins/operations/execution/carryover_drafts.py)按当前在线站内账号归集待核对填写和[公开页差异](../../plugins/operations/web_draft_discrepancies.py)，同次填写只计一次，支持[人工核对和撤销](../../plugins/operations/web_draft_reviews.py)，保留原始回执和防重。[网站手动回复和通知](../../plugins/operations/execution/carryover_inbox.py)按原消息归集，未决步骤可回到原通知核对。[桌面提醒](../../plugins/operations/execution/carryover_notices.py)按主题运营日去重，断线重领前重查，已通过旧版回退办结演练。[手动回复登记](../../plugins/operations/site_reply_checks.py)后暂停复制和拟稿，支持[网页只读比对](../../plugins/operations/site_reply_evidence.py)与人工办结。未计为自动发送成功。[旧快照长测](../../evals/operations_platforms/soak.py)仅记录到 29,052 轮，约 80.76 小时，末条为 RuntimeError，缺少 rollback.log | 继续复测磁盘写满、共享目录不可访问、长时间调度及实际睡眠唤醒。旧记录不得折算候选版本时长 |
| 0.4.8 创作约束，已做本机回归 | [创作卡试写](../../plugins/operations/training/creative.py)区分写法与事实，核对本人素材、同题重写及送审。[富文本与人工审核](../../tests/plugins/test_operations_creative_release.py)检查原稿、另存副本、直接编辑、来源更新、分发及纠错 | [回退与重放](../../evals/operations_platforms/creative_training_rollback.py)后复核授权及防重。[原十题](../../tests/evals/test_operations_creation_regression.py)逐题验证正反例。[范文写稿与中断恢复](../../evals/operations_platforms/creative_recovery_rollback.py)使用新旧插件交替回读，检查注入的故障之后不重复写稿。保留真实新题盲评待验 |
| 0.4.9 选题与创作预览，已做本机回归 | [二期方案](../operations-creative-writing-pilot-v2.md)首批已接入[四种选题判断与表达形式](../../plugins/operations/topic_value.py)，可在桌面核对、保留或恢复。已用合成样本验证自动跳过与跨版本回读。[标题对照和局部修改](../../plugins/operations/creative_preview.py)已做本机回归，内部作品名独立保留，无标题仅预览 | [多图送审](../../plugins/operations/training/images.py)已做本机调序及逐图复核。[暂不发与恢复](../../plugins/operations/creative_decisions.py)已验跨账号隔离和回退。另验 12 个新候选、6 组同图同文双预览。未验证平台无标题发布 |
| 0.4.10 采用与反馈，进行中 | [改稿与采用依据](../../plugins/operations/writing_outcomes.py)按作品核对人工改动、人工审核和已核实发布的选题反馈。暂不发只计数量，可暂停或恢复单篇参考。[普通改稿](05-acceptance.md#普通稿件改稿建议)按同一作品的最终文字变化计票，撤销改动后撤下不再满足条件的建议。[分项参考](05-acceptance.md#普通稿件分项参考)对标题与正文分别计票，已验单项暂停、重算及旧版回读。[推荐采纳](05-acceptance.md#创作偏好分项采纳与场景复核)已验手动混改、逐项撤销和跨场景过期拦截。[业务依据复核](05-acceptance.md#运营经验撤回与推荐失效)覆盖经验撤回、跨日过期、资料替换和试验失效。[训练记忆核对](05-acceptance.md#训练记忆的暂停与失效)覆盖候选暂停、失效票数重算、确认及撤回。[作品范文和评分](05-acceptance.md#v050-作品范文和评分回读)已验平台隔离、失效暂停、单项撤销和跨包恢复。[同文计票与范文去重](05-acceptance.md#v050-同文计票与范文去重)已验同一正文不同入口只计一票、较早批改与撤销后重算。[跨站作品对比](05-acceptance.md#跨站作品的选题对比依据)已验原审批与授权、独立作品计数、依据解释及撤回。[试稿读数更正](05-acceptance.md#普通试稿读数更正与判断停用)已验原值留存、建议失效及新旧版本防重。[平台复盘引用与补录](05-acceptance.md#平台复盘引用与补录)已验补录后暂停旧经验、保存前复核与跨版本恢复。[试验账号与复盘撤回](05-acceptance.md#试验账号与复盘撤回)已验新旧账号切换、推荐复核与试稿撤回。[单日试验](05-acceptance.md#单日试验与任务平台匹配)已验任务匹配、旧版错配提示与同作者两期复盘。[试验实际采用](05-acceptance.md#试验改动的实际采用与撤回)已验单独确认、撤回及旧结论失效。[原作品核对](05-acceptance.md#从运营经验核对原作品)已验列表外作品查回、采用记录与偏好独立。[改稿建议记录](05-acceptance.md#改稿建议的单项撤销与取消忽略)已验单项撤销、后续手改保护与取消忽略。[普通改稿取样](05-acceptance.md#普通改稿分项取样与副本去重)已验分项计数、相同副本去重与旧版忽略决定 | [二期评审](../../evals/operations_creation/pilot-v2.md)已验证独立批次、输入冻结、失败计入分母与离线导出，仍缺本人标注、授权照片和同条件实测回执。已有稿件和授权保持原样 |
| 0.4.11 业务闭环，进行中 | [采集至选题反馈](../../tests/plugins/test_operations_agent_journey.py)已在隔离库串联专用 Agent、授权实拍、人工审核与排期、一次写入许可和两次只读核对。[平台资料换版](05-acceptance.md#平台研读资料换版与撤回)已验旧观察失效、研读写入复核和回退后重新研读。[已存样稿依据](05-acceptance.md#已保存试稿的依据核对)已验引用失效提示、历史登记保留和指标回读。五站收件与逐条回复、六站分发通过离线浏览器演练。[接管前的确认失效](../../tests/plugins/test_operations_site_approval_epoch.py)，已批准排期通过[升级回退](../../evals/operations_platforms/site_approval_rollback.py)。十三组合成页面通过[候选复核与预约改版](05-acceptance.md#确认搜索候选与预约改版报告)、冻结与[重新探索](../../tests/plugins/test_operations_search_repair.py)。评论通知与空白草稿教学已演练前台中断、回退、独立复验及[收件回执丢失](../../tests/plugins/test_operations_web_lesson_recovery.py)。[网页回复只读核对](05-acceptance.md#v050-网页回复核对与回执重传)已验账号切换、接管和原评论变化后拒绝过期结果，原回执重传不重复结算。[网页正文入库回执](05-acceptance.md#网页正文入库回执)已验断线只读核对、换窗失效、待读和旧版兼容。[正文版式复核](05-acceptance.md#确认正文步骤前复核版式)已验同址改版、敏感表单与跨版本隔离。[跨站分发批准回执](05-acceptance.md#跨站分发批准回执)已验断线核对、双站回退与防重。[逐条回复批准](05-acceptance.md#逐条网页回复批准回执)已验本机核对、原账号与原评论绑定、回退防重。[网站教学复验](05-acceptance.md#自定义网站教学冻结与复验)已验冻结原因、近期页面防重和栏目隔离。[定时收件身份](05-acceptance.md#定时收件的当前身份核对)已验按站暂停、旧请求失效与原授权保留。[多站拟稿](05-acceptance.md#多站拟稿跨轮分配)已验跨轮顺序、中断防重与三条上限。[重加网站后核对原回复](05-acceptance.md#重加自定义网站后只读核对原回复)已验同主题恢复、切换失效和历史回执同步。模型和页面使用本地样本 | 真实账号及跨平台网页兼容性待授权验证。学习不授权，敏感或身份不明即停，提交不明仅核对 |
| 0.4.12 运行恢复，进行中 | [轮询领取事务](../../tests/plugins/test_operations_poll_commit.py)覆盖心跳后才加锁、领取后目录独占、状态查询失败回滚和失效缓存。[九组负载](../../evals/operations_platforms/poll-claim-results.json)共 2,016 次轮询、1,008 条只读任务均有回执，八组新旧窗口离线演练通过。[五进程跨天演练](../../evals/operations_platforms/overnight_dispatch.py)覆盖唤醒、占用、补报、接管和原动作核验。[网页回复超时](05-acceptance.md#网页回复超时恢复)覆盖未领取退回、双窗口竞争、跨天两主题与只读核对重试。[跨站分发](05-acceptance.md#跨站分发超时与接管恢复)已验超时、接管后拒绝旧版自动核对和读数保护。[预约搜索断线](05-acceptance.md#预约搜索断线与重启)覆盖响应丢失、并发领取及回退后重启。[试运营样稿写入](05-acceptance.md#普通平台试运营样稿写入复核)覆盖账号变更、输入撤回、跨天、并发试稿额度和旧版回读。[跨天登记](05-acceptance.md#普通试稿跨天登记与断线确认)覆盖实际发布日期、时区、并发防重与断线只读核对。[试稿采样](05-acceptance.md#普通试稿跨时区采样与回执)覆盖跨时区换算、同刻去重、断线和迁移回读。[单轮拟稿回执](05-acceptance.md#单轮拟稿名额与执行回执)已验并发上限、迟到草稿拒绝和中断记录。[本机回复防重](05-acceptance.md#自定义网站本机回复防重与版本切换)已验重加站点、换账号位置、事务回滚和两次源码插件升级。[每日共享回复额度](05-acceptance.md#自定义网站每日共享回复额度)已验换账号位置、跨日、最后一次额度并发和旧版未领取预留。隔离样本中没有重复提交或未授权外发 | 真实连续运行与打包环境仍待验，候选版须独立长测 |
| 0.5.0 交付，进行中 | [存储升级](../../plugins/operations/storage_schema.py)、[业务迁移](../../plugins/operations/portable.py)和[打包](../desktop-development.md)均有既有入口。[自定义网站回复](05-acceptance.md#自定义网站回复跨配置防重)经两次独立配置迁移，重新添加网站后仍拦截已办理及结果不明的回复。[创作卡跨版本迁移](../../evals/operations_platforms/creative_transfer_rollback.py)已在独立配置核对三图顺序、原账号、素材重授权和人工审核。[Mac 轻量包](05-acceptance.md#v050-本地轻量预览)通过构建、镜像、签名和后台启动检查。[本地工作草稿](05-acceptance.md#v050-纯本地草稿升级与回退)已用 0.3.0 和 0.4.0 两组真实包内运行时完成升级、回退、再升级和独立还原。[本地导入中断](05-acceptance.md#v050-本地业务导入中断恢复)在两组包内进程中完成重试。[共享原图与旧备份回读](05-acceptance.md#v050-共享原图与旧备份回读)已核对原图、撤回记录与跨主题隔离。[草稿逐图授权](05-acceptance.md#v050-草稿逐图授权)已通过三组包内回读与桌面组件验证。[本地草稿真实窗口回退](05-acceptance.md#v050-本地草稿真实窗口回退)已完成两组新旧窗口交替编辑。[首次暂存回读](05-acceptance.md#v050-首次保存前的本机恢复)核对窗口重载、撤销删除和首次保存。[备份前草稿核对](05-acceptance.md#v050-备份前核对本机草稿)已完成三组真实窗口演练并独立还原六份归档。[多窗口草稿冲突](05-acceptance.md#v050-多窗口草稿冲突)已验证过期对照失效、保留两版及备份回读。[训练记忆迁移](05-acceptance.md#v050-训练记忆迁移核对)已验证失效依据过滤、迁入停用、逐条核对和两组跨包再次迁移。[本地交接](../desktop-development.md#本机交接安装包与开发增量)分开生成试用说明与增量源码，接收端按基线独立核对提交。[发行流程离线回归](05-acceptance.md#v050-发行流程离线回归)已复核此前 13 项失败，另验证下载状态与更新清单 | 含平台的窗口升级演练在页面变化暂停检查处未通过，平台窗口回退和再次升级待验。真实签名、公证与线上更新未验。其他电脑接收与安装仍待验证。候选版本单独运行 168 小时，外部条件另列 |

2027-01-01 从 `operation` 的 `f0913d7538` 续做。以上阶段按验收范围划分，版本发布另行确认。手机端冻结。功能完成后用同一候选版连续长测 168 小时，旧记录不折算。

创作验收保留原 10 题回归，另取 10 道独立新题，由用户盲评。新版胜率至少 70%，原样可发率至少 60%，含少量修改的可用率至少 80%。双拒、失败和超时均计入分母。离线演练和模型自评不能代填用户选择。

## 首轮复核

登录诊断、启动回归和原长测中断的证据见[开发交接](../handoffs/2026-12-26-operations-v050.md)。在 `db01834b56` 上复现「今日成果」只统计模型调用初始预留。一次真实会话使用本地模拟模型，发出三次请求，总览显示一次。另一个混合台账样本总览显示两次、日报显示六次。总览现在与日报共用按运行和类别归集的计数，新增用途、追加次数及豁免次数。模型供应商实际收费、缺失用量及每个完成任务的成本还需分别核实。

## 首轮技术债

1. 登录读取器与观察回调相对交接点分别增加两处分支。序列化脚本必须自包含，任务接管后不得提交过时的观察结果。
2. 快速启动夹具以名称代替已授权图片，且模拟窗口在模型工作期间无持续心跳。分别验证文件读取和调度准入，不能删掉原评论断言或放宽线上校验。
3. 旧长测的受控主题库有 29,053 条已结束的账号命令和 4 条完成的运行记录。最后成功轮次到失败间，系统时间前进 36.310 秒，单调时钟前进 9.961 秒。工作区库最后一次调度采样与失败时间相差约 3 毫秒，`wait_until` 比该次采样晚 20 秒，符合[唤醒保护](../../plugins/operations/scheduling.py)分支。调度器返回等待时，旧长测要求立即完成，因而未计入最后一次读取。证据可定位到时钟差触发等待，无法区分真实睡眠与系统校时。保留生产保护，不拼接长测。
4. 代码入口和历史验证以[代码地图](../code-map.md)、[验收记录](05-acceptance.md)及[源码交接](../handoffs/2026-12-22-operation-handoff.md)为索引。后续按提交补证，模块已有实现不等于完成联调。

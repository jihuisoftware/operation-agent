# 01　现状审计

[总览](README.md) · [执行设计](02-execution.md) · [平台学习](03-learning.md) · [交付计划](04-delivery.md)

**结论**　现有系统足以作为专用运营 Agent 的基础。需要优先解决三个问题：一个窗口代表一个账号执行者、平台能力散落在前后端、写入权分散在多个业务模块。现在直接拆成多个进程或三个独立插件，会先把已有的事务和授权判断切断。

## 1. 范围与可信度

基准为 2026-12-19 的 `1992246c0c`，与[实际打包提交](https://github.com/jihuisoftware/operation-agent/commit/27cd113d97)相比只有 README、使用指南和交接记录有变化。审计开始时工作树干净。以下标记适用于全文。

- **实测**来自项目测试、静态计数和临时库探针，详细口径见[复现说明](README.md#复现方法)。
- **代码事实**来自指定入口、调用者和回执处理路径。文件引用按基准提交定位。
- **风险**表示将现有结构直接扩展到手机或未知平台时可能出现的失败模式。没有把推演写成已经发生的生产故障。
- **建议**属于设计决策。未连接真实手机，未登录真实平台，未检查个人数据或生产密钥，未对外发帖、评论。未做侵入式安全测试、平台规则合规认证或连续七天运行验收。

覆盖仓库主要运行层、运营插件和桌面侧的静态依赖，深入追踪调度、发帖、互动、只读、学习和恢复。既有发布与登录机制沿用 [0.3.0 验收记录](../handoffs/2026-12-19-operations-030.md)作为历史证据。未逐行复审所有历史适配器或第三方插件。

## 2. 实测规模与依赖

| 范围 | 文件 | 物理行数 | 观察 |
| --- | ---: | ---: | --- |
| 运营插件 Python | 307 | 38,106 | 262 个直接在根目录，含下行 |
| 其中 dashboard | 27 | 2,141 | 私有 API 与请求归属 |
| 桌面运营 TS/TSX，不含 test/spec | 224 | 28,052 | 190 个直接在根目录，含 12 个 debug 文件和辅助夹具 |
| 运营后端测试 | 131 | 20,341 | 仅 tests/plugins/test_operations*.py |
| 桌面运营测试 | 83 | 10,210 | 同目录的 test/spec |
| 开发调试 Python | 11 | 1,079 | devtools/operations*.py，单列 |

上表不代表安装包大小或运行时可达代码。仓库级扫描还覆盖了 agent、gateway、cron、state、hermes_cli、tools、pm 和 Electron 主进程目录，逐目录结果见[原始快照](baseline.json)。这些共享模块同时服务其他功能，不能将它们全部计入运营代码。

| 依赖图 | 有向边 | 多节点强连通分量大小 | 解读 |
| --- | ---: | --- | --- |
| Python 仅模块直接顶层 import | 693 | 无 | 未发现这个口径下的静态环 |
| Python 计入函数、条件和类型分支内的 import | 1,749 | 211、2 | 存在大范围双向可达，不能直接按文件夹断开 |
| TS 静态值导入及再导出 | 541 | 无 | 已有隔离值得保留 |
| TS 加上显式类型和字面量动态导入 | 681 | 4、3、2、2、2、2 | 包含类型依赖，逐环确认运行时影响 |

每条边表示不同文件之间一对有向引用，同文件重复引用合并。强连通表示组内沿这些边彼此可达。它不能说明每次启动都加载了这些模块，也不能推断运行耗时。Python 使用 AST 解析相对和绝对导入，顶层仅计模块正文的直接导入。TS 使用 TypeScript 语法树，识别相对路径、`@/`、常见文件和 index 入口。未解析运行时字符串、依赖注入、SQL、反射、所有路径别名或 IPC，所以需要继续查业务路径。

**四个值得处理的集中点**

1. [policy.py](../../plugins/operations/policy.py)被 145 个插件文件引用，[store.py](../../plugins/operations/store.py)被 118 个引用，后者反向引用 48 个插件文件。分别从图中排除 Store、Policy 后最大组还有 199、201 个文件，同时排除仍有 182 个。单独移动这两个文件解决不了其余依赖。应先分离纯规则、持久化和事务编排，保留受控的函数内延迟导入。
2. [Store](../../plugins/operations/store.py)是最大 Python 文件，627 行。它同时初始化库、同步资源、处理权限和额度、认领命令、恢复超时、接收回执。源码中匹配直接 SQL 写入的候选文件涉及 objects 79 个、actions 和 commands 各 20 个。正则扫描会漏掉动态表名，也可能匹配注释，不能据此宣布 79 个独立写入者。先把不可逆动作的写入路径逐条登记。
3. [worker.tsx](../../apps/desktop/src/plugins/operations/worker.tsx)和 [browser.ts](../../apps/desktop/src/plugins/operations/browser.ts)分别向外引用 23、22 个运营模块。`BrowserCommand` 在 16 个文件出现，`Guest` 在 21 个文件出现。网页导航、登录、任务领取与业务提交耦合，无法直接给手机传一个模拟的 Electron Guest。
4. 165 个桌面运营文件导入插件 SDK。本次路径解析未看到从运营目录直接导入宿主 store、lib、components 的边。外部指向该目录的静态文件有一个看板消费者和两个测试夹具。检索 agent、gateway、cron、hermes_cli、tools 的 Python 源文件未命中直接 `import plugins.operations` 或 `from plugins.operations`。仍存在产品配置、动态加载和脚本注入，不能据此宣称业务已完全解耦。

## 3. 当前系统如何工作

```mermaid
flowchart LR
  UI[桌面运营 UI] --> SDK[插件 SDK 与私有 HTTP]
  SDK --> Scope[Profile 和工作区归属]
  Chat[业务对话] --> Auth[会话范围与确认]
  Scope --> Ops[Operations]
  Auth --> Ops
  Cron[Cron 每分钟触发] --> Tick[工作区轮转与阶段选择]
  Tick --> Ops
  Ops <--> DB[(目录库 / 主题库 / 运行归属库)]
  Ops --> Model[模型任务及受限取证工具]
  Ops --> Q[actions 与 commands]
  W[网页执行窗口] -->|轮询| Broker[按账号代理领取]
  Broker --> Q
  W --> Guest[平台网页和专用脚本]
  W -->|提交许可与回执| Ops
```

| 边界 | 已有能力与证据 | 处理建议 |
| --- | --- | --- |
| 产品入口与扩展 | [产品配置](../../hermes_cli/data/operations-profile.json)、[插件注册](../../plugins/operations/__init__.py)、[桌面入口](../../apps/desktop/src/plugins/operations/plugin.tsx) | 保留一个插件的启停与版本边界。工具面、插件目录和渠道仍由产品配置管理 |
| Agent 与工具 | [TextSession](../../plugins/operations/writing_agent.py)、[角色工具](../../plugins/operations/agent_tools.py)、[证据检查](../../plugins/operations/agent_evidence.py) | 任务开始时固定可用工具及证据范围。工具只读授权与控制操作分开；新增技能不重建会话提示词 |
| 对话与审批 | [会话范围](../../plugins/operations/assistant_scope.py)、[工具确认](../../plugins/operations/assistant_tools.py)、[执行回执](../../plugins/operations/assistant_execute.py) | 继续绑定会话、目标、轮次、审批与请求签名。设备不自行取得业务权限 |
| Gateway 与私有 API | [宿主门禁](../../hermes_cli/web_server.py)、[路由组合](../../plugins/operations/dashboard/plugin_api.py)、[作用域解析](../../plugins/operations/dashboard/workspace_api.py) | 沿用连接身份与 Profile 认证。作用域在请求内设置并恢复；目录级方法、用量接口及单主题省略规则不能直接套用到新写接口 |
| 调度 | [ensure_schedule](../../plugins/operations/runtime.py)、[工作区轮转](../../plugins/operations/workspace_runtime.py)、[调度](../../plugins/operations/scheduling.py) | Cron 用 no_agent 定时脚本触发，业务阶段、停排、重验和额度留给运营域。设备不再创建第二个 Cron |
| 策略与经验 | [经营计划](../../plugins/operations/operator_plan.py)、[改排](../../plugins/operations/operator_planning.py)、[实验](../../plugins/operations/operator_experiments.py)、[专项学习](../../plugins/operations/operator_learning.py) | 复用目标、样本与历史决策。现有改排限制人工改动及已执行任务，不能让新设备绕开 |
| 费用 | [用量账](../../plugins/operations/model_budget_ledger.py)、[恢复](../../plugins/operations/model_budget_recovery.py)、[调用跟踪](../../plugins/operations/model_trace.py) | 保留主题与 Profile 限额、pending/unknown 以及调用归属。接入视觉观察与技能验证的成本，未知价格单列 |
| 本机能力 | [窗口主进程](../../apps/desktop/electron/main.ts)、[访客页面](../../apps/desktop/src/plugins/operations/use-operations-guest.ts)、[运行时配置](../../apps/desktop/electron/data-paths.mjs) | 网页维持隔离分区。新的硬件连接由桌面宿主管理，禁止把凭证、设备句柄或通用命令接口交给网页 |
| 分发与运维 | [轻量构建](../../scripts/bundles/native.py)、[升级](../../apps/desktop/electron/updater/operations-preview.ts)、[业务导出](../../plugins/operations/portable.py) | 手机工具按需交付、按架构锁版本。升级前做数据回放；业务包导入不恢复设备绑定或执行许可 |

## 4. 数据归属和事务

空白 Profile 中真实执行 [probe.py](probe.py)。下表是完成首次初始化后、尚未调用所有业务模块时的非系统表数。仅反映本次快照。

| 连接角色 | 空库表数 | 关键事实 | 将来承载 |
| --- | ---: | --- | --- |
| main，主题数据库 | 25 | settings、objects、runs、actions、commands、workers、wake_workers、platform_logins 等 | 业务动作、尝试、提交记录、回执和主题观察引用 |
| directory，Profile 的 workspaces.db | 34 | businesses、topics、accounts、account_claims、account_leases、charges、资源及预算等 | 账号映射、平台清单、终端注册、能力状态与跨主题唯一约束 |
| operator，运行归属库 | 3 | owner、departures、submissions | 继续作为跨 Profile 当前业务与提交切换屏障，不存原始手机内容 |

- [business_run.database/current/active](../../plugins/operations/business_run.py) 对正式目录从默认根确定 operator.db；所有权含目录、业务与 epoch，多个 Profile 共享一项活动业务选择。共享运行约束不赋予跨 Profile 数据读取权。不要把单个进程、当前窗口或 `os.environ` 当作当前用户。
- [Workspaces.connection](../../plugins/operations/workspaces.py) 关联 operator；[Store.connection](../../plugins/operations/store.py) 将目录库和运行归属库挂到主题连接。空库三者的 journal_mode 均实测为 `delete`。跨库事务与外部平台点击之间没有原子性。[SQLite ATTACH 文档](https://www.sqlite.org/lang_attach.html)说明跨文件崩溃原子性受主库类型和日志模式约束。不能为降低轮询时间直接改成 WAL。升级前逐库读取真实模式，异常布局先禁止跨端写。
- 消息表由[消息存储](../../plugins/operations/message_storage.py)按需初始化。带工作区时使用目录级 inbound_messages，消息 ID 由槽位、账号、类型和目标形成。公开资料、私有消息、账号身份、浏览器分区具有不同共享范围。[资料账](../../plugins/operations/collection_ledger.py)已有按主题与 URL 的认领，不能据此跨端匹配同一帖子。
- [桌面分区](../../apps/desktop/src/plugins/operations/use-operations-guest.ts)使用 Profile、连接、工作区账号与 manualSite 推导持久分区。这个账号槽位和网页登录的实际平台账号是两种身份，连接在 Android 上的 App 也可能登录了第三个账号。

## 5. 三条端到端路径

### 5.1 图文发布

1. [发稿计划](../../plugins/operations/publication_plan.py)在到期时检查[同文冲突](../../plugins/operations/publication_conflict.py)及容量。[Store.reserve_action](../../plugins/operations/store.py)和[跨主题发布预留](../../plugins/operations/publication_shared.py)保留目标与尝试、已有历史及扣费关系。审核通过、排期、已提交、已发布是不同事实。
2. [workflow.browser](../../plugins/operations/workflow.py)入队并循环读取状态、续租。执行时间与队列时间分开计算。[Store.claim](../../plugins/operations/store.py)在事务中检查当前业务、接管、暂停、同主题运行命令、策略版本、批次、[发布防重](../../plugins/operations/publication_dispatch.py)及[账号租约](../../plugins/operations/workspace_execution.py)。
3. [worker](../../apps/desktop/src/plugins/operations/worker.tsx)领取带 scope 的命令，保存路由归属并核验电源状态。[browser.ts](../../apps/desktop/src/plugins/operations/browser.ts)读取发布前基线、准备内容、走提交许可并等待页面结果。[browser-command](../../apps/desktop/src/plugins/operations/browser-command.ts)提交 ack 或 interrupted。
4. [permit_submit](../../plugins/operations/business_run.py)校验活动轮次、worker、命令类型、时效及账号，登记 operator.submissions。现有记录使用替换写入，承担切换屏障；不能直接当成多终端的一次性消费凭证。[回执](../../plugins/operations/store.py)还处理重复、迟到、旧轮次与释放租约。
5. [超时判定](../../plugins/operations/command_interruptions.py)对已认领但无充分证据的写入保守推定可能已提交。断线后“没收到回执”不能推导为“没有发布”。多端必须继续保留这个语义。

### 5.2 主动评论、通知回复与私信

- 主动评论走 interact，网页先读取对象、[评论基线](../../apps/desktop/src/plugins/operations/browser.ts)，提交后核对实际结果。审核回复还走 [message_review.check_execution](../../plugins/operations/message_review.py)，校验收件授权、审核记录、FAQ 版本及 verify_only。[私信](../../plugins/operations/direct_messages.py)另有会话和确认约束。
- [通知同步](../../plugins/operations/notification_intake.py)分平台读取并可逐栏落库。[授权判断](../../plugins/operations/interaction/authorization.py)贯穿读取和写入。读取通知不应被解释为允许回复，回复也不推出允许主动评论或私信。
- 对新设备，单靠 `kind` 无法决定风险。message_review 既可能是提交也可能是核验，account 还承载只读清单和重验。必须按具体意图、目标和副作用重新分类，逐条回放。

### 5.3 添加网站与学习

[自定义平台](../../plugins/operations/manual_platforms.py)校验名称、网址和重复项，把 `manual-…` 快捷方式按账号保存在 preferences。[平台页](../../apps/desktop/src/plugins/operations/platform-pages.tsx)标记“仅手动操作”。[平台发现](../../plugins/operations/platform_discovery.py)从证据研究候选，[试运营](../../plugins/operations/platform_trials.py)记录草稿和人工结果。现有 `capabilities()` 的研究/拟稿标签不能充当实际 UI 自动化能力。

已注册的 [登录平台](../../plugins/operations/login_status.py)、[通知配置](../../plugins/operations/policy.py)和[网页命令](../../apps/desktop/src/plugins/operations/types.ts)都有有限枚举。在[网页脚本边界](../../apps/desktop/src/plugins/operations/browser-document.ts)中，pageScript 在执行前限定 HTTPS 和两个小红书主机。这个约束保护的是具体适配器。新站点需要独立的来源约束、观察器与动作解释器，不能删除现有检查或把所有手动网址加入小红书白名单。

扫描未发现运营路径内 USB/Wi-Fi 手机执行、示范事件编译器或通用平台技能发布链。仓库中的 Android 模拟器目录项、通用计算机控制和运营工作流具有不同的权限与生命周期。

### 5.4 复用与重复建设判断

| 看似相同的能力 | 实际边界 | 处理决定 |
| --- | --- | --- |
| 单主题与账号轮询 | [worker_api](../../plugins/operations/dashboard/worker_api.py)直接调用 Store，[workspace_api](../../plugins/operations/dashboard/workspace_api.py)接入账号轮转。通知、路由与接管返回值不完全相同 | 保留两个入口，先统一准入与命令投影的行为样本。多端不能再增加第三条独立业务派发链 |
| 网页 cookie 分区、登录观察与执行授权 | 分区承载会话，登录观察回答当前账号是谁，提交许可回答这一动作此刻能否发生 | 不合并为一个“在线”标志。把三种状态分别显示，手机也要满足相同语义 |
| Agent 的通用浏览器工具与桌面运营页面 | [独立浏览器启动](../../tools/browser_launcher.py)和运营 webview 有不同的账号、安装条件及授权上下文 | 不能把通用浏览器当作账号执行失败的自动后备出口，也不把手机桥暴露给通用终端工具 |
| 用户经验、平台研究和可执行技能 | 经营经验解决策略问题；研究记录平台适配性；操作技能需要动作词汇、目标验证和执行许可 | 共享证据引用与撤回，分别管理生命周期。模型生成的“我会操作”不能写入已验证能力 |
| 模型预算与任务额度 | 模型账本记录调用用量与待结算状态；[账号用量](../../plugins/operations/workspace_execution.py)约束业务动作 | 分开记账，用 action/attempt 做归因。重试不能重复预留同一个不可逆动作，实际多次模型调用仍要分别入账 |
| 备份、回收站与设备证据 | [可携导出](../../plugins/operations/portable.py)有选择地保存业务内容，[回收站](../../plugins/operations/recycle.py)处理对象恢复，[证据存储](../../plugins/operations/evidence_storage.py)负责诊断与清理 | 复用清理、预览与脱敏流程。设备授权和原始录制默认不随业务导出；不得在导入时重放旧命令 |

## 6. 性能与验证

**轮询探针**　单机、同一活动业务、同一账号、无命令、`busy=False`、`notify=True`。每档预热一次，记录七次 [workspace_broker.poll](../../plugins/operations/workspace_broker.py)。用 Python 审计事件统计 sqlite3.connect 调用，不等于 SQL 语句数、磁盘连接峰值或持续打开的文件数。

| 主题数 | 每次连接调用 | 保存样本中位数 | 范围 |
| ---: | ---: | ---: | ---: |
| 1 | 20 | 15.81 ms | 15.49–17.50 ms |
| 4 | 50 | 44.03 ms | 42.77–45.08 ms |
| 8 | 90 | 84.34 ms | 81.75–97.67 ms |

第一轮并行运行其他测试时同样得到 20、50、90，耗时中位数分别为 20.6、75.6、153.3 ms。两轮均为本地合成数据，不外推真实设备吞吐量。当前[执行时钟](../../apps/desktop/src/plugins/operations/execution-clock.ts)目标间隔 2 秒。假设 8 主题、3 个独立执行器照搬现有路径且均能按时轮询，则连接调用约为 135 次/秒。应按目录统一索引待办、合并账号轮询，设备只续自己的心跳。索引只提供候选，最终仍需回源核验。

**互斥探针**　在临时主题连接的同一事务中调用 `claim_account`，依次申请 account、verify，结果为成功、拒绝。释放首租约后第二条成功。该探针验证准入规则，没有模拟真实并发；同主题还受 running 命令检查限制。唤醒心跳在 connected 中可见、普通 workers 为零；与[现有 15 秒连接时效](../../plugins/operations/worker_heartbeat.py)相符。

**本次回归**　后端 131 个运营测试文件共 932 项通过，桌面 83 个运营测试文件共 478 项通过。临时加载 FastAPI 并排除 /debug 前缀后得到 162 个不同路径、179 个操作，GET 80、POST 88、PUT 11。路由计数不能证明认证或字段契约正确。本轮没有运行全仓所有测试。

## 7. 按风险排序的改造清单

| 编号 | 优先级 | 已知约束与扩展风险 | 首个控制点与验证 |
| --- | --- | --- | --- |
| A1 | P0 | 账号租约按槽位，真实身份按平台和执行器观察。放宽互斥可能让同一实际账号借两个槽位重复写 | 建立受限的账号绑定和业务幂等键。两个终端同目标竞争，只能有一个许可 |
| A2 | P0 | 提交前后分布在网页脚本、电源日志和数据库。手机断连或业务切换可能留下未知提交 | 持久化提交屏障、代次和迟到回执。模拟许可后崩溃，禁止自动换端重发 |
| A3 | P0 | 自定义站点能显示内容，不具备可信操作语义；页面可能指示模型访问越权资源 | 有限动作、来源校验、脱敏、明确授权。恶意页面与未知按钮禁止产生写动作 |
| A4 | P0 | 设备可能连接到错误 Profile、远端后端或错误登录账号 | 本机配对、命令与连接绑定，断线重验。跨作用域回执不解锁他人任务 |
| A5 | P1 | 轮询开销随主题数增长，复制窗口会扩大锁和连接压力 | 单一账号调度入口与候选索引，记录连接数、等待和饥饿情况 |
| A6 | P1 | 多处分散写库，三库加硬件动作不能靠一次网络调用原子完成 | 按动作归属收口写操作，新增迁移及断电恢复演练 |
| A7 | P1 | 固定平台枚举、宽泛 payload、平台专用脚本容易让每次扩展都跨层修改 | 先做只读意图契约，内置适配和学习流程都走统一权限检查 |
| A8 | P1 | 录屏和视觉推理会增加隐私、存储和费用风险 | 本地采样、按需视觉、用量预留、撤回与清理演练 |
| A9 | P2 | 根目录拥挤与超大依赖组提高改动成本 | 先限制新增反向依赖，再逐业务迁移。不得用减少文件数代替行为验收 |

P0 表示扩展到新端或新平台写入前必须解决的设计风险，不是对当前产品漏洞或事故的认定。详细验收见[交付计划](04-delivery.md)。

# 营运智能体 v1.0 持续开发

2026-12-19，分支 `operation`，起点 `1992246c0c`（0.3.0）。用户要求设置持续开发到 v1.0 的目标。接手时有上轮已验证的审计文档和复现脚本，已独立保存为本地提交 `1aa3796f38`。路线见[交付计划](../architecture/04-delivery.md)，依次做业务模块化、设备执行协议、平台目录与教学、经营反馈、Android、多端协同和分发稳定性。版本按验收推进。当前无真机、真实对外操作或新版本公开发行记录。

## 首批 · 0.3.2 运营命令边界

基准 `1aa3796f38`。将 Store.claim 内的选择、准入和领取移到 [execution/claim.py](../../plugins/operations/execution/claim.py)，保留同一 SQLite 事务、账号租约、活动业务轮次、重验和接管行为。新增的 [意图分类](../../plugins/operations/execution/intents.py)供普通入队、领取、超时判断、提交许可复用。六类旧命令继续使用原字段，领取结果另带 intent。它不授予执行权。直接入队不能替代审核或动作预留。

- [桌面分类](../../apps/desktop/src/plugins/operations/command-intent.ts)从旧字段独立判断，兼容未携带 intent 的合法命令。冲突或无法识别时返回未开始的阻塞回执，不进入网页。登录中断测试的收件模拟载荷补上实际来源 reply。
- 新增的 11 个后端边界用例在实现前均失败。另有 [26 条前后端共用样本](../../apps/desktop/src/plugins/operations/fixtures/command-intents.json)，验证读写与超时语义。未知已领取任务按可能提交处理，不能据此自动重发。
- `scripts/run_tests.sh tests/plugins/test_operations*.py` 132 文件、944 项通过。桌面运营区 84 文件、505 项通过。调整夹具位置及桌面分类函数后，后端契约 12 项和桌面相关 95 项复测通过。桌面 typecheck、修改的命令模块 ESLint、`scripts/check --base 1aa3796f38` 12 项通过。
- 下一批按 [01–03 工作包](../architecture/04-delivery.md)实现可回放的只读请求与模拟终端。现有 v1 队列只接收已知命令，新协议在协商和分流前不得写入 v1 队列。现有网页脚本调用 start/ack 的契约与电源恢复需保持。后续补齐拒绝任务的关联消息核对、设备代次和提交防重故障矩阵，不把模拟通过当作真机验证。

## 验收范围

每阶段执行真实业务路径和回归，记录是否覆盖设备、账号、付费模型及连续运行时长。用户先前要求其他电脑配合的验收先跳过。无真实授权时用模拟站点、离线夹具和临时 Profile。不能把此前特定预览版的发布确认延伸到未来版本。实机、签名公证及 168 小时验收单列，不能用改版本号代替。

## 第二批 · 只读搜索与模拟终端回放

2026-12-19，基准 `88c8507d52`，开始时工作树干净，首批已本地提交。

- 看板小红书搜索使用 [SearchRequest](../../plugins/operations/execution/search.py)，仍编译为既有 account / xiaohongshu_collection 指令。网页将稳定笔记标识投影为 content.search 观察，网页登录参数不进入该投影。旧版回执缺少 observation 时继续解析原链接，保留已签名链接供同一网页读原帖。通用进度只保留操作和搜索数量。账号、规则、业务、主题与轮次在入队和领取时核验。
- 提取[小红书账号绑定检查](../../plugins/operations/execution/xhs_account.py)，同步发布、采集、调试与看板回执调用方。[网页执行器](../../apps/desktop/src/plugins/operations/collection-page.ts)已使用[统一只读入口](../../apps/desktop/src/plugins/operations/read-search.ts)。手机端目前仅在测试中重放合成样本，覆盖同一目标的多链接、空结果、断线和过期代次，未接触真机。
- 变更前观察到非法采集参数可经普通入队存入、领取前变更的规则仍会发向网页。运营后端全量 133 文件 958 项通过，之后增加 3 个额外字段拒绝用例，相关 5 文件 53 项通过。桌面运营区 85 文件 515 项通过，typecheck、修改模块 ESLint、12 项项目检查通过。
- 下一步优先完成设备登记与只读尝试的持久化归属、过期回执隔离、明确的接管与撤回。当前只读对照没有跨设备写权限、真实设备连接或持久化的设备表。随后把相同的有限搜索接口接入用户主动选择的未内置网页，做两个不同布局的只读演示站点。不要将未知平台加入内置小红书脚本的域名白名单。

## 第三批 · 网页只读终端与回执隔离

2026-12-19，基准 `db1a02fec3`，开始时工作树干净。对应[工作包 04](../architecture/04-delivery.md)的网页部分。

- 账号轮询声明 `read_protocol=2` 后，服务端在当前 Profile 的目录库登记[网页执行窗口](../../plugins/operations/execution/endpoints.py)，任务与只读尝试在主题库同事务领取。每个窗口按账号隔离，使用现有的 15 秒存活期。只有已协商窗口领取的 `content.collect` 获得执行凭据。未协商的旧窗口仍用原协议。窗口标识不能作为持久手机身份或写权限。
- 账号、业务轮次、规则版本、执行者、租约、终端代次和请求目标均参与回执校验。[桌面执行窗口](../../apps/desktop/src/plugins/operations/worker.tsx)在代次变化时停止旧读取。接管、唤醒、断线和登录状态变化后，等待方也可关闭失效读取。过期回执不能释放下一次租约。休眠日志只可报告未提交的只读中断。搜索、笔记、不可访问及失败回执分别校验。
- 基线先验证了 6 项缺失的归属约束。在实现中又复现了 5 项等待、账号、协议和混合回执问题，以及超时后重放休眠记录失败。通过临时 Profile 的私有 HTTP 接口检验轮询、拒绝错误凭据和重复回执。独立窗口并发领取、任务等待、休眠以及桌面中途断线均使用隔离数据，未在真实站点操作。
- 回退时先暂停新采集，让已领取任务完成或确认中断，核对尚未确定结果的写入，关闭所有新版窗口后再一起回退桌面和后端。数据库只增加表、索引和清理触发器，无需删除或重置业务资料。旧版后端不会校验新版读取凭据，不能在新任务执行中途直接降级。完整升级与回滚演练仍待做。
- 下一批把同一篇笔记的多次观察关联到资料详情，区分找到卡片与读到正文，避免重复建档和泄露网页签名参数。手机仍仅有模拟回放。实体设备的配对、双通道切换、设备撤销与跨设备操作均未验收。
- 本批验证通过。后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 134 文件 975 项，桌面 `vitest run src/plugins/operations` 85 文件 518 项，桌面 typecheck、修改模块 ESLint、`scripts/check --base db1a02fec3` 12 项及 `git diff --check` 均通过。

## 第四批 · 同一篇笔记的多窗口来源记录

2026-12-19，基准 `fe6e6d980c`，开始时工作树干净。接续[工作包 04](../architecture/04-delivery.md)。

- 真实看板采集走[原来的搜索与正文流程](../../plugins/operations/kanban_collection.py)。只有成功且已协商的只读回执能生成[观察记录](../../plugins/operations/execution/observations.py)。使用平台笔记编号对应的规范链接，命中旧资料时仍复核业务、登录、接管、配置和任务归属。正文复用不产生新读取，也不再扣费。不同原帖即使标题和正文相同也独立保存。
- 主题库把发现和读取记录关联到具体资料，按资料与命令去重。资料在回收站时不可见，恢复后保留记录，永久移除时清理。旧窗口的历史没有可核验的终端身份，保留原来的看板来源标记。详情独立查询，记录仅返回窗口序号、操作、接收时间与统计，最近五条按新到旧排列。不同主题即使资料 ID 相同也不会共享这些记录。无新工具、模型调用或写入平台的权限。
- 基准测试复现了资料详情缺少观察统计。新增桌面用例还复现了请求切换后旧详情继续显示，已把结果与请求上下文、资料编号绑定。模拟网页窗口经真实看板、命令队列、租约与数据库验证。未访问真实账号，未使用 USB 或 Wi-Fi 手机。观察次数仅代表采集流程的结果，不能当作物理设备数、平台浏览量或独立用户数。
- 回退时停下采集并关闭窗口后回退该批代码，新增表和触发器无需清理。下一步接入[手动平台](../../plugins/operations/manual_platforms.py)的显式搜索教学。先对当前选择的业务和主题做服务端校验。保留未授权站点的纯手动浏览方式，不得将未知域名加入内置站点执行脚本白名单。
- 后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 134 文件 977 项通过，补充彻底删除后记录清理的断言后，相关 4 文件 39 项复测通过。桌面 `vitest run --maxWorkers=4 src/plugins/operations` 85 文件 520 项、typecheck、修改模块 ESLint、`scripts/check --base fe6e6d980c` 12 项及 `git diff --check` 均通过。

## 第五批 · 手动平台的搜索示范、两次验证和单次使用

2026-12-19，基准 `51a35c7f3c`，开始时工作树干净。完成[工作包 05](../architecture/04-delivery.md)的首条用户示范路径。开发版入口见[使用说明](../user-guide.md#教助手搜索新网站开发版)，不改变公开下载的 0.3.0。

- [操作面板](../../apps/desktop/src/plugins/operations/search-lesson.tsx)只在当前手动 HTTPS 平台前台展示。用户手动完成一次站内搜索，点击识别后才检查结构。仅识别[限定的单参数搜索路径和公开链接](../../apps/desktop/src/plugins/operations/search-lesson-reader.ts)，支持文章和列表。确认步骤后逐次允许试跑。每次一页，最多核对 5 条。桌面超时 20 秒，账号租约上限 30 秒。未添加模型工具、任意脚本或定时任务。网站可能记录查询。已发出的请求无法撤销。
- [教学后端](../../plugins/operations/search_lessons.py)按当前 Profile、业务下的主题、账号和网站记录规则，独立于内置平台枚举。使用已登记的网页窗口、代次、业务轮次和账号租约。只核对通过的试跑可更新版本，两个关键词和两组非空结果都要不同。对照使用加盐摘要，验证完成后清除首组摘要。站点页面和桌面执行者提供的结果属于观察证据，不能证明站点实际登录身份或自动授予执行权限。
- [接口测试](../../tests/plugins/test_operations_search_lessons.py)在实现前返回 404，另复现了切换主题后旧窗口不能释放自己的试跑租约。现允许原执行者以原凭据取消，不能把结果写入新主题。移除平台会删除该账号下对应的所有教学规则，停用仅清除本主题规则。收起面板会放弃未确认示范并停止后续读取。保留手动入口和现有登录分区。
- 后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 135 文件 981 项通过。桌面 `vitest run --maxWorkers=4 src/plugins/operations` 86 文件 537 项通过，调整移除提示后另复测 3 文件 43 项。typecheck、所改桌面模块 ESLint、`scripts/check --base 51a35c7f3c` 12 项和 `git diff --check` 通过。[无头 Chrome 离线验证](../../evals/operations_platforms/README.md)运行两次均通过。分别用真实浏览器表单和压缩后的读取器验证两种受控页面，前后台另有组件与私有 HTTP 测试。未连接真实账号或手机，未完成打包 Electron 联调。
- 回退先结束试跑，停用需要删除的规则，等待在途租约结束，关闭新版后再一起回退前后端。保留新表无需清库，旧版不会读取规则。当前规则只有修订号，尚无历史版本恢复。下一批应补齐技能目录、脱敏导出、旧版保留与回滚、漂移隔离和协同纠错。自主探索、非标准搜索站点、多端回放与授权计划仍需后续验收。

## 第六批 · 搜索技能目录、改版暂停、重新示范和回退

2026-12-19，基准 `a233274bc9`，开始时工作树干净。接续[平台与技能目录和网页学习](../architecture/04-delivery.md)的网页搜索路径。

- [目录与历史界面](../../apps/desktop/src/plugins/operations/search-lesson-versions.tsx)在「运营平台 → 搜索技能」按当前主题查看状态，无需打开网站。通过显式字段选择导出搜索模板到剪贴板，只包含格式、搜索意图、网页类型、路径、参数名和结果布局。复制不含站点、账号、查询、样本、租约或权限，没有导入后执行的接口。
- [读取器](../../apps/desktop/src/plugins/operations/search-lesson-reader.ts)区分布局变化、目标变化和结果不明确。页面结构和已确认规则不符时停止，并由[当前窗口](../../apps/desktop/src/plugins/operations/search-lesson.tsx)带本次执行凭据报告。后端按活动业务、选中主题、绑定账号、窗口代次、租约和规则修订号核验。有效报告在同一事务内冻结此规则并释放本次占用，重开后仍拒绝使用。网络错误和用户暂停不作为新布局证据。
- [版本管理](../../plugins/operations/search_lesson_versions.py)区分步骤版本和并发修订号。重新识别展示原步骤与候选，用户可以放弃或确认。历史快照只留规则及验证元数据。回退仅取同主题、账号、站点内曾验证的快照，复制成新版本并清空试跑进度。替换和回退不允许覆盖在途租约，不能沿用旧许可。停用删除当前主题的全部版本，移除平台时按账号清理。旧版只有修订号的规则按版本 1 读取，不补造日期。
- 变更前，私有接口不支持改版上报和目录读取，桌面 4 项新测试失败。补测针对错误执行者、伪造原因、过期修订、回退后禁止直接搜索、清理与主题隔离、旧版升级、实际剪贴板内容、完整面板流程。[离线 Chrome 验证](../../evals/operations_platforms/README.md)在两个不同布局上均通过，包含中途改版、停止旧版、重新识别和两次新试跑。每个站点 8 次文档请求，页面由本地拦截提供。
- 回退应用代码前应结束在途读取、备份目录库并关闭新版。旧应用不识别历史版本，冻结时已移除活动规则字段。不要在旧版中改写或重建同一规则后直接覆盖新版数据。已验证规则级回退和旧数据升级，尚未做安装包降级演练。未使用真实账号、手机或付费模型。当前仍需用户手动示范，下一批做公开页面的有限自主探索、唯一入口判定、歧义请教与用户确认。运行质量统计、非标准页面、手机适配和自动运营授权仍待实现。
- 通过 `scripts/run_tests.sh tests/plugins/test_operations*.py` 135 文件 984 项、桌面 `vitest run --maxWorkers=4 src/plugins/operations` 86 文件 543 项、桌面 typecheck、修改模块 ESLint、`scripts/check --base a233274bc9` 12 项、`git diff --check` 及上述独立 Chrome 验证。

## 第七批 · 从公开首页自主查找入口并请用户消歧

2026-12-19，基准 `62f563105e`，开始时工作树干净。实现[网页自主探索与协同学习](../architecture/03-learning.md)的站内搜索入口路径，使用方法见[开发版指南](../user-guide.md#教助手搜索新网站开发版)。

- [桌面入口选择](../../apps/desktop/src/plugins/operations/search-discovery-panel.tsx)只在手动 HTTPS 站点、当前业务选中主题、尚未保存搜索规则时出现。用户主动查找后，[受限观察器](../../apps/desktop/src/plugins/operations/search-discovery.ts)检查根首页或 `/home` 中最多 8 个表单。只采纳可见、同源、单参数的常见公开 GET 搜索路径，最多列出三个不同入口。没有可确认入口、存在重复控件、验证码、支付或登录等风险时，请用户手动示范。发现多个入口时必须由用户选择。查找本身不访问结果页，不读取输入值，不调用模型。
- 明确展示目标与公开关键词，点击允许后由[教学后端](../../plugins/operations/search_lessons.py)核验窗口、账号、主题、业务轮次、修订号和账号租约。重新检查主页代次、候选集合和目标，直接导航到已确认的单个搜索结果页，不提交站点表单。结果需匹配选定路径、参数、关键词和公开链接结构。探索只向后端回报候选规则与数量，不送出结果编号，不写入关键词或自动创建技能。候选确认、两次验证和逐次使用仍各自独立。已发出的请求无法撤销，站点与浏览器可能保留搜索记录。
- 基线两条新 HTTP 行为测试因缺少一次性探索许可失败。开发中复现首页同址重载后可继续旧探索，另有屏外控件、组合自动填充字段、可编辑区域和空结果引导共五项失败，均已补测修复。无头 Chrome 的两个本地拦截演示站覆盖单入口和双入口、临时隐藏字段阻断、重新确认、候选与手动示范一致、改版和重新验证。每站 10 次文档请求，未使用真实网站账号、手机、外部模型或付费服务。
- 回退前先收起学习面板，等待本次占用结束或 30 秒租约到期，退出新版再一同回退前后端。无新增表和全局工具。旧流程仍支持从结果页手动示范。未覆盖任意站点、非标准脚本控件、原生手机界面、站点实际账号身份、打包程序全链路及长期运行。下一步关注按版本记录试跑与单次使用的成功、失败、取消和未确认结果，评估学习质量、恢复演练和现有经营反馈接线。不可将用户的探索步骤当作长期自动执行授权。
- 本轮验证通过。后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 135 文件 986 项，桌面 `vitest run --maxWorkers=4 src/plugins/operations` 87 文件 581 项，桌面 typecheck、修改模块 ESLint、`scripts/check --base 62f563105e` 12 项、`git diff --check` 和[独立 Chrome 验证](../../evals/operations_platforms/README.md)均通过。

## 第八批 · 逐版本核对搜索技能的运行质量

2026-12-19，基准 `f96aff6ade`，开始时工作树干净。落实[技能生命周期中的执行计量](../architecture/03-learning.md)，操作说明见[用户指南](../user-guide.md#教助手搜索新网站开发版)。

- [版本计数](../../plugins/operations/search_lesson_quality.py)把已成功领取的试跑和单次搜索分开计量。获准后即计入分母，未领取、查找入口和探索不计。成功、失败、主动暂停、安全拦截、人工接管、未确认、进行中互斥。单次搜索明确空结果是成功的子集，试跑空结果或第二组结果没变化是失败。未确认不会变成有依据的成功。无历史样本不回填。按版本累计，旧版快照保留，新版本和回退副本从零开始。
- 复用现有规则 JSON 和账号租约。单次领取、结算、确认接管和历史归档随原事务更新。目录读取用当前租约和窗口代次投影进行中或未确认，不触发后台写入。被接管的搜索释放自己的租约，不能动其他网页任务。旧客户端无法说明取消原因时保守记为未确认。有效的负例试跑先结算再报错，原窗口的清理请求按一次性摘要识别，不重复扣计。统计不保存搜索词、结果编号、失败原文或设备标识，复制模板不含统计。
- [桌面回执](../../apps/desktop/src/plugins/operations/search-lesson.tsx)只在服务端支持时发送停止类别，超时与页面失联没有明确结果时保留未确认。[目录和历史版本](../../apps/desktop/src/plugins/operations/search-lesson-quality.tsx)显示样本量和成功率，包括空结果说明。该数据只描述平台搜索执行，不参与经营成效判断。没有新增模型调用、后台定时任务或外部遥测。
- 在实现前观察到 3 项后端用例缺失统计字段、5 项桌面用例缺少展示或停止原因。另实测旧客户端在不合格试跑后仍会清理，修复后原窗口可完成清理，不影响已开始的新任务。回退前结束进行中的读取再退出新版，旧版不会显示计数。旧版若覆盖同一规则，不能保证保留新版计量，建议保留目录库备份。尚未完成跨安装包降级或真机联调。
- 下一阶段按 [0.5 经营反馈](../architecture/04-delivery.md)核对真实的指标登记和比较链路。[复盘输入](../../plugins/operations/operator_planning.py)和[实验分组](../../plugins/operations/operator_experiments.py)目前带平台、账号及指标口径，尚无独立的观察时长。优先保证同口径、同账号、同观察周期，处理缺失值、重复外部对象和样本不足。保留现有批准及人工接管边界。
- 本批验证通过。后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 135 文件 989 项，桌面 `vitest run --maxWorkers=4 src/plugins/operations` 87 文件 585 项。桌面 typecheck、修改模块 ESLint、`scripts/check --base f96aff6ade` 12 项、`git diff --check` 及[两个本地无头 Chrome 演示站](../../evals/operations_platforms/README.md)均通过。浏览器演练只验证页面执行，统计在临时 Profile 的 HTTP 测试和桌面组件测试中核对。

## 第九批 · 经营指标口径、作品去重和独立观察周期

2026-12-19，基准 `1e11fbb34c`，开始时工作树干净。开始[0.5 经营反馈](../architecture/04-delivery.md)的指标和试验复盘路径。未改变发布、评论、私信许可、调度额度或会话工具。

- [指标口径](../../plugins/operations/metric_basis.py)用于 JSON 导入、[试运营登记](../../plugins/operations/platform_trials.py)、[日报复盘](../../plugins/operations/feedback.py)、[两周经营重点](../../plugins/operations/business_strategy.py)和[试验判定](../../plugins/operations/operator_experiments.py)。按平台、实际账号、名称、统计定义、单位、观察小时分组。在同一组中按稿件和已知作品身份去重，使用最新读数。读数缺失计入缺失篇数，不按零处理。公开作品链接按既有规则规范化，小红书复用笔记原生编号。导入的作品编号只保留摘要，模型输入不带去重键。
- [人工登记](../../apps/desktop/src/plugins/operations/trial-record.tsx)区分人工发布方式和实际账号标识，已登记账号不能由后续读数覆盖。日期是观察截止日，时长用正整数小时。旧版未填写的字段不按当前登录或文字猜测补齐。旧报告保留快照，旧记录仍可查看，缺少平台、账号、稿件、时长或口径的读数不参与新的比较。原有 6 项正例缺少维度，补齐夹具并独立覆盖缺失维度的负例。详见[导入指南](../user-guide.md)。
- 试验复盘只采用同口径的试验与对照，提交结论前复核原读数。根据运营日期和观察时长保守排除重叠周期，时长变化重新积累两期证据。历史结论缺少可验证窗口时不作为新建议依据。结果列表、经营重点和日报详情显示样本量与缺失篇数。没有稳定的外部作品编号或可确认的同一链接时，只能按稿件去重。人工账号和指标来自用户提供的证据，未在线验证真实平台身份。按日期判断独立周期，未提供小时级的开始、结束时刻。
- 在基准复现了时长混排、同一外部作品自我对照、字段缺失和滚动观察期重叠等 9 个失败用例。随后验证链接变体、模型输入、历史结论和试运营引用的 4 个问题。另有两项桌面用例在加字段前失败。通过临时 Profile 的 HTTP 导入、真实试运营账本与复盘、日报快照、桌面登记及经营重点组件验证。未连接真实账号、付费模型或设备。
- 回退时退出执行端并保留业务数据备份。新增字段保存在现有记录内，未改表结构。旧代码不识别观察时长，会混合不同周期，回退后不应直接按旧版跨期结论改排。下一批沿[改排决策](../../plugins/operations/operator_planning.py)、[计划状态](../../plugins/operations/operator_plan.py)和[任务卡片](../../apps/desktop/src/plugins/operations/operator-tasks.tsx)继续推进，优先让用户核对依据、反例、成本和复查日期，可撤销仍未执行的调整，不触碰已审核发布和已人工确认的任务。
- 验证通过。后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 136 文件 1,011 项，桌面 `vitest run --maxWorkers=4 src/plugins/operations` 88 文件 587 项。桌面 typecheck、修改模块 ESLint、`scripts/check --base 1e11fbb34c` 12 项和 `git diff --check` 均通过。

## 第十批 · 可核对和撤销的日内改排

2026-12-19，基准 `311590dafb`，开始时工作树干净。接续[经营反馈](../architecture/03-learning.md)与[0.5 交付计划](../architecture/04-delivery.md)，使用步骤见[今日计划与运营经验](../user-guide.md#今日计划与运营经验)。

- [建议校验](../../plugins/operations/strategy/choices.py)接受本轮资料、公开提问、指标和已验证试验的支持与相反依据。两组不能重叠，越界引用、非法复查日拒绝。引用反例时进入人工确认。记录调整目标、候选相对评分、改排理由、复查条件和建议日期。无明确日期时标注默认一周后，缺少评分时标明部分使用默认值。日期仅供复查参考，不新增定时任务、额度或发布权。
- [计划写入](../../plugins/operations/operator_planning.py)在持锁事务中重读任务资格和调整前的实际快照，防止用人工修改后的最新版本号覆盖人工决定。原有私有任务接口增加 undo，用户确认时只发任务、主题、业务轮次和版本。[撤销事务](../../plugins/operations/plan_undo.py)核对当日、截止时刻、授权账号、策略、任务版本、最近智能体调整和运行记录。只有尚未开始且无人处理的可调整任务能恢复为待执行。排期、发布、评论、已接手和已批准的任务不在可撤销范围。
- [有效版本](../../plugins/operations/operator_decisions.py)用于实际派发和[桌面任务卡](../../apps/desktop/src/plugins/operations/operator-tasks.tsx)显示。恢复上一步要求、理由、优先级和证据，保留完整历史。一次撤销会成为该任务的人工决定，后续助手不能再改排这项任务。若有两次自动调整，只恢复到第一次。撤销按任务计入近七天纠正统计。撤回匹配的未确认送达的待审提醒，已在桌面显示的通知不能收回。
- 初次 13 项后端行为测试和 2 项桌面测试未通过，后续复现了撤销后仍收到过期待审提醒。新增[18 个后端用例](../../tests/plugins/test_operations_plan_undo.py)，包括领取并发、错误账号、重复请求、轮次变化、模拟模型返回与私有 HTTP 操作。回退应用代码前请保存业务备份并停止调度。旧版不理解撤销事件，仍可能按被撤销的旧优先级排序，不能在有这类待办时直接切回旧调度器。
- 下一批按 0.6 启动本机 Android USB 只读原型，再处理显式 Wi-Fi 配对。先核对[设备边界](../architecture/03-learning.md)与 Electron 主进程、preload、桌面声明的接线。禁止自动扫描网络或向模型暴露通用命令通道。没有真机时用受控终端覆盖连接、断线、撤销和作用域，同时将真实设备验收单列。历史阶段的安装包降级、连续运行和实际经营效果仍未验收。
- 验证通过。后端 `scripts/run_tests.sh tests/plugins/test_operations*.py` 137 文件 1,029 项，桌面 `vitest run --maxWorkers=4 src/plugins/operations` 88 文件 589 项。桌面 typecheck、修改模块 ESLint、`scripts/check --base 311590dafb` 12 项及 `git diff --check` 均通过。使用临时业务库、私有 HTTP 和桌面组件，未操作真实账号或调用付费模型。

## 第十一批 · Android USB 临时只读连接与单帧预览

2026-12-19，基准 `615e124a98`，开始时工作树干净。在 Mac arm64 上完成 [0.6 设备宿主](../architecture/03-learning.md)的 USB 工程原型。入口为「运营平台 → 连接手机」，见[使用说明](../user-guide.md#通过-usb-查看-android-手机开发版)。公开版本不变。

- 复用已安装的 Android SDK Platform-Tools。主进程[设备适配器](../../apps/desktop/electron/android-usb-adb.ts)按固定参数调用本地 ADB，不接受网页、模型或渲染器提供的命令、程序路径、序列号或文件名。只列出有线设备。libusb 无 USB 标记时须能由 ADB 唯一选中。应用不扫描局域网，不带入整个 Android SDK。首次用户检查可能启动系统 ADB 服务，该服务自己的配对和授权由用户管理。
- [主进程](../../apps/desktop/electron/android-usb.ts)核对实际本地连接、当前窗口路由、配置名、主框架、可信桌面页面和窗口焦点。设备选择与查看一帧分别经过系统确认。[会话](../../apps/desktop/electron/android-usb-session.ts)在内存中持有随机票据和独占连接，手机变更、窗口销毁、路由切换、电脑锁定或睡眠后需重连。将原有窗口路由清理迁入[窗口路由表](../../apps/desktop/electron/window-connection-route.ts)，保留原预览转发的清理行为。
- [手机面板](../../apps/desktop/src/plugins/operations/android-usb.tsx)仅在用户打开后按需发起操作。连接后每 5 秒检查一次，主进程的闲置连接 30 秒失效。单帧读取在确认前后与截取后核验前台窗口、应用、锁定和唤醒状态，限制 PNG 大小和尺寸，拒绝歧义，原始缓冲区用完清零。画面显示最多 15 秒，收起面板即结束会话。单帧是整屏，需用户预先隐藏通知与敏感资料，无法防止截取瞬间的所有系统浮层。没有手机编辑、发布、点击或模型读屏能力。
- [复现方法](../../evals/operations_platforms/README.md)包括真实 ADB 1.0.41（Platform-Tools 37.0.0）连接仅回环地址的合成设备服务，以及隔离 Electron 使用实际 preload、主进程 IPC 和模拟设备与确认回复。前者实测参数引号差异并复测通过。另复现 5 项锁定标记、输入受限、屏保及多屏误判后修正。最终 `vitest` 覆盖运营区、Android、窗口路由、连接注册、Profile、远程路由与 preload，97 文件 768 项通过。桌面 typecheck、USB 和相关路由及账号模块 ESLint、`scripts/check --base 615e124a98` 12 项及 `git diff --check` 均通过。未改后端，未启动真实 Gateway 或连接真实手机。
- Node 22.23.2 使用工作区已有 native-deps、本地 Git 安装戳和 `scripts/build/desktop.mjs` 在独立临时目录编译完整 Darwin arm64 桌面产物，未覆盖现有安装。构建时为本批提交前的工作树，`hermes-build.json` 记录 sourceHash `53677f4055e2a76efca49946f52dc5bcadc5496e824b684fc465c0d6e507c8ba`，outputHash `bd962be54f50662d05249b05f59076d5f6d6ac2830f91b12faa4e5cb60fe67b9`。Vite 提示既有 advancedChunks 选项弃用。此验证不包含 DMG 制作、安装或公证。
- 回退前断开手机并退出桌面应用，再一起回退主进程、preload 和界面。无持久化配对表。系统级调试授权需在手机上另行撤销。下一批按显式配对、稳定设备身份、Profile 独占和撤销代次推进本地 Wi-Fi，不能凭 IP 或设备型号合并，也不要在无用户操作时自动尝试连接。真机授权/断线、厂商系统状态差异、Windows 驱动、凭据存储、跨进程持久设备归属、主应用完整联调、移动端教学和长稳均待验。

## 第十二批 · Android 局域网配对、归属和撤销

2026-12-19，基准 `b732a0de9d`，起始工作树干净。在本地 Mac arm64 继续 0.6 开发。入口见[无线连接说明](../user-guide.md#通过局域网连接-android-手机开发版)。未改后端、版本号或公开安装包。

- [配对表单](../../apps/desktop/src/plugins/operations/android-wifi.tsx)只在用户选择 Wi-Fi 后出现。用户输入手机显示的地址和六位码，本机弹窗确认配置与地址。[无线适配器](../../apps/desktop/electron/android-wifi.ts)只接受本机直连私有 IPv4 网段，配对码走子进程标准输入，使用后清零输入缓冲区。配对与连接分开，列出绑定无需连接。选择后核对本地 ADB 的具名 TLS 服务、地址、传输编号、Android 版本及手机序列号。遇到歧义、断线或地址变化即停止，不扫描网段，不自动切换到另一通道。
- [设备登记](../../apps/desktop/electron/android-bindings.ts)使用本机桌面 userData 下的 `android-bindings.json`，保存带盐的配置名、序列号与无线设备标识摘要和随机登记号、代次，不保存配对码、明文地址或序列号。摘要用于关联，同机持有文件者仍可能推测低熵字段。系统调试信任由 ADB 和手机单独管理。仅支持单个桌面宿主，绑定后同一手机的 USB 与 Wi-Fi 共用[独占会话](../../apps/desktop/electron/android-usb-session.ts)。解除绑定、锁屏等事件通知现有窗口清除画面。
- [本地配置变更](../../apps/desktop/electron/desktop-profile.ts)成功后撤销旧窗口身份、已配对登记和进行中的请求，重命名也需重新配对。远程同名配置和失败请求不触发。桌面外的配置修改、进程在后端成功和本机清理之间退出或磁盘故障仍可能留下旧记录。清理失败会提示用户撤销系统授权，在修复前勿复用原配置名。后续需用持久的配置实例标识并核对恢复场景。
- 先复现网络地址变更、有线身份不符及 4 项配置生命周期断言失败，再修复并增加配对中途撤销用例。最终 Vitest 覆盖运营区、USB/Wi-Fi、窗口与远程路由、连接注册、配置与变更和 preload，共 99 文件 820 项通过。桌面 typecheck、设备及变更相关模块 ESLint 和 `scripts/check --base b732a0de9d` 12 项通过。[两段离线验证](../../evals/operations_platforms/README.md)均通过，真实 ADB 客户端访问回环合成服务，真实 Electron 与沙箱 preload 使用模拟手机和确认应答。未连接真实手机或账号。
- Node 22.23.2 使用已有 native-deps 和工作树安装戳，在独立临时目录运行 `scripts/build/desktop.mjs` 生成 Darwin arm64 桌面产物。`hermes-build.json` 的 sourceHash 为 `f83cfde72b39d2ffc9f0e5ccbff6bf7144f64048bf8611cf92f58954e7b3a583`，outputHash 为 `d4c6b037a201b4c3df5c3d71b54c5b806df7b5ebe0d0d2012bed3aa8e0c95b11`。Vite 仍提示 advancedChunks 弃用。未制作或安装 DMG。
- 回退前需在每个配置下解除绑定，在手机上忘记该电脑，退出桌面，再整体回退主进程、preload 和界面。旧 USB 版本不读取无线登记，不执行跨通道归属限制。下一批推进受控素材传输、用户接管与手机教学。Android 真机握手、无线发现与重连、厂商标识格式、双手机、Windows、升级恢复、正式分发及 168 小时实跑仍待验。

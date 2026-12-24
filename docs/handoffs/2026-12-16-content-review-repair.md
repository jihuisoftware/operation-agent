# 稿件审核修复

2026-12-16，基准 `f16da556b6`，开始时工作树干净。已实现，未提交。

- 在原有技术异常复检之后处理当天自动写稿的审核问题。按原稿每天仅允许一个独立修复任务，每个空闲轮次处理一篇。复用现有预算、版本记录、审核和排期，未降低门槛。
- [代码导航](../code-map.md#可选内容审核)。`repair_queue.py` 校验生产记录、授权与变更历史。仅采集上限或每日新稿目标变化时允许按当前策略重检。人工、旧日、已有发布记录、组图和待核对的付费任务不自动改写。
- `content_repair.py` 按原因修订正文、重做封面或复检。保留原版本，未通过时返回需人工核对。`runs` 的唯一约束保护执行与取消。桌面端展示“稿件审核修复”，不添加单独的生产模块开关。
- 修改前新增的回归用例中 6 项失败，修复后 `scripts/run_tests.sh tests/plugins/test_operations_{flexible_day,automatic_review,review_policy_http,content_autorepair,content_review,content_revision,content_writer,content_versions,workflow,plan_reruns,runtime_resume,kanban_publication,model_budget,content_repair,designer,designer_revisions,cover_assessment,upcoming,review_fixes,model_recovery}.py --tb=short` 通过 213 项。桌面 Vitest 的 upcoming、today-tasks、attention-page、plan-editor、token-usage/visuals 通过 25 项。改动文件 Ruff 和 `git diff --check` 通过。
- 使用临时数据副本核对入队条件和记录投影。已运行的定时调度自动加载新代码，观察到真实复检和重新设计任务。未手动调用生产、发布或重启服务。后续核对可按 `runs.stage='content_repair'` 查询。

## 每篇原稿每天最多修复两次

2026-12-17，基准 `62ab2a1844`，开始时已有 README 和首页交接记录改动。首次修复沿用原有的执行记录标识，结果为 `needs_attention` 或 `failed` 且仍符合条件时，下一空闲轮次可按最新审核意见再修一次。两次共用原稿和运营日计数，取消、跳过、执行中和已完成的任务均停止追加。正文修订、重做封面和图文复检共用两次机会，写稿过程的两轮修订单独计算。封面请求按修复任务去重，队列和执行记录显示轮次。

基准上新增的三项正文及取消用例失败，另复现第二次封面修复取回第一次失败结果。修复后按上文同组 20 个文件执行 `scripts/run_tests.sh`，216 项通过。改动文件 Ruff 和 `git diff --check` 通过。使用隔离测试数据和模拟模型，未触发实际发布或重启后台。

## 2026-12-24 封面兼容、配图筛选和技术重试

基准 `72116898c3`。用户目录的封面插件仅返回设计方案，缺少首图判断。现接受完整的新封面设计，仍要求渲染、实图评审和稿件复检。明确无效的首图判断继续拦截。视觉检查区分可选建议与必须修复的问题，按实际页数返回无关配图页码。重做封面时不再把这些图片作为参考或保留在新版中，旧版留在稿件历史。

修订只查询已关联的授权素材。用出错稿件只读重建请求，输入从 80,005 降至 29,514 字符，保留全部 3 条引用。输入校验在修订异常处理内，技术中断会结束本次记录并释放未完成的修订次数。修复队列按运行编号读取 `repair_interruption`，每天每篇最多额外重试一次。已保存修订后复检中断只重跑检查。历史记录不追溯改写，只读回放确认已耗尽次数的 5 篇均未重新入队。

新增用例在修改前复现 5 项失败。改后用 `scripts/run_tests.sh` 运行 58 个相关文件，474 项通过，包含技术重试耗尽、复检恢复、保留有效配图与拒绝不完整封面方案。`python scripts/check --base HEAD` 通过 12 项，`git diff --check` 通过。使用临时库和模拟模型，未替换本地插件、重启后端、重新调度旧稿或发布图文。

## 2026-12-24 封面设计回复解析与原题排版

基准 `0403613e32`。14:55、14:57 的两次修复都在用户目录 2.0.1 封面插件的设计回复解析处中断。两次均触发单轮上限，未留存完整回复。内置插件和当前开发配置下的插件已采用相同的单对象解析规则。用户目录原文件另存于该配置的 `cover-designer-backup-0fq2qtsk`，重装插件可能覆盖本地修补。

`designer_workflow.render_round` 对重做封面时特定的格式错误和未完成摘要使用一次本地原题模板。保留候选去重、实图评审、授权和整稿复检。设计与审核回复的解析见 `plugins/cover-designer/cover_response.py`。原逻辑下 6 项用例失败。覆盖插件和运营审核路径的 `scripts/run_tests.sh` 共 17 个文件、241 项通过。对已安装插件进行了离线加载、模拟回复、实图渲染和驳回验证。未重启后台，未改写原稿或运行记录，未调用线上模型或发布。

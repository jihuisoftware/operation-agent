# 手动平台搜索教学的离线浏览器验证

在已安装工作区依赖和 Google Chrome 的电脑上，从仓库根目录使用 Node 22 和项目测试 Python 运行以下命令。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search.mjs
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search-schedule.mjs
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search-schedule.mjs --series
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search-schedule.mjs --lost-series
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search-schedule.mjs --materials
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/search-schedule.mjs --reading
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/search_series_rollback.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/search_series_rollback.py --reading
```

十三组合成页在 `search.mjs` 中分别验证改版后重新查找入口。前台许可仅访问一个结果页，探索后旧规则仍冻结，结果与手动示范一致，保存为新版本后重新试跑两次。另运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/search_repair_rollback.py`，本地需有 `a42abc8c7a`。六个独立进程在隔离业务库交替加载新旧插件。旧版两次回读分别应看到原规则冻结、新规则零次验证，两者都不能直接搜索。最后检查旧版统计、账号释放和零外发命令。

两条 `--reading` 命令各按真实时钟等到第二个预约分钟。Chrome 演练只在本地拦截的 HTTPS 页面运行。第一轮中的文章在第二轮消失，核对完整网址后应只有一次访问。预览后未入库，另行确认后只有一次读取和扣次。双进程演练需要本地 Git 提交 `be72b1d280`，旧版能处理普通分时搜索，却不能接手待读预约。检查同址已有试运营登记时仍能独立预览和入库，不增加作者或试运营核对记录。

`--series` 按真实时钟连续观察四个整分钟。第一轮查到一项，第二轮新增一项，第三轮只对调顺序，第四轮不应发出请求。检查今日计划中的新增数量和停止原因。单独运行[分时预约回退演练](search_series_rollback.py)需要本地 Git 提交 `4bd8b008d8`。两个进程共用临时业务库和实际时钟，旧版尝试按单次预约领取、执行和提交回执，均应拒绝。新版完成两轮且不能重放上一轮凭据。

`--materials` 先用合成正文执行一次教学、验证和入库。头一轮命中该网址，第二轮换成另外两个结果，第三轮只对调顺序。完成后从原面板核对头一轮的资料。故意丢失复用响应，重新查询后取消复用。预期两次标记操作都只提交一次，没有另外的站点请求，仍只有一条正文读取和一次扣次。

[前台预约](search-schedule.mjs)在离线 Chrome 中加载真实搜索面板，使用本地控件替身、合成网页和临时业务库。先登记两次不同结果的试跑，再由面板取消一次预约、重新预约。按真实时钟等到下一个至少还有 12 秒的整分钟。到点前不能发起搜索，之后只能发送一次指定关键词的 GET，今日计划显示一条结果，未读取正文或保存资料。无需账号，不发送外部请求。

`--lost-series` 单独运行。在临时业务库已提交后，分别丢掉首次预约与分时搜索结果的响应。重新打开学习面板，核对首次预约已取消、后一次仅保留一条完成记录，等过下一时刻后检查没有多发请求。另用 `scripts/run_tests.sh tests/plugins/test_operations_search_interruption.py` 验证撤销与领取竞争。执行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/search_interruption_rollback.py` 需本地有 `e0e44b4dbb`，五个进程使用同一临时库，覆盖回退后旧请求迟到和重启后的原请求撤销。

[脚本](search.mjs)用 esbuild 打包并压缩实际桌面读取器，在 Playwright 新建的无头 Chrome 实例中执行。十三个演示域名使用本地拦截返回 HTML。页面只接受本站首页与搜索页的 GET 请求，其余请求一律中止。不需要登录、模型凭据或正在运行的 Gateway。

第四、五站分别在 `section` 和 `role="region"` 的搜索结果区外加入相同布局的推荐内容。对调两个区块的先后次序，检查每个词只命中自己的结果，空结果时也不会取推荐编号。移除结果区标记并保留原来的卡片或列表，应冻结当前版本。规则只存布局类型，不接受网站提供的选择器。第六站用 `aria-labelledby` 引用分区自己的可见标题，每个词对应不同的标题编号。分区判断只支持固定的中、英、日、韩文标签。正文联测另验证区外链接不能取得教学许可。

第七、八站使用无 ARIA 名称的分区，分别以中文和英文的纯文字标题标明结果列表和文章卡片，标题含括号数字。换词时复用两个分区，先互换标题，150 毫秒后修改一个文字节点，430 毫秒后才完成更新。确认得到当前结果，移除标题分区后原技能冻结。

第九站在结果区内同时展示文章和帖子。探索和手动示范都应先得到两种分类代码，未选择前不返回任何链接编号。模拟用户选定「帖子」后，核对换词引起的栏目换序、所选栏目为空和改版。分类选择和保存均不增加验证次数。

第十站在 `/ja/community/posts/` 使用相对地址 `find`，第十一站在 `/library/` 使用 `guides/search/results`。两站的结果页都省略表单地址。核对浏览器手动搜索与探索得到相同规则。试跑时在申请许可期间改成登录地址，记录所有请求（包括被拦截的请求）和返回结果编号的次数，均不得增加。恢复表单后还需正常通过两次验证。第十一站另在确认前插入隐藏字段，检查规则仍为空、没有导航、没有读取结果编号。

第十二、十三站在 `/` 和 `/ja/` 的同一地址搜索，参数名为 `s`。等待浏览器的具体查询词出现在网址后，再检查手动示范。临时替换成普通推荐卡片时，不能读取链接或生成规则。恢复命名的结果区后继续演练。改版时改用另一种带明确标识的结果布局，验证旧规则会停用。

先在单入口和双入口首页上查找表单，核对候选只包含路径和参数名。选择后在页面中加入隐藏字段，确认助手在访问结果页之前停止。恢复原表单后，重新选择入口并允许一次搜索。脚本核对推导出的步骤与结果数量，再回到首页用真实表单搜索，比较两条路径的结果。第三站从 `/ja/` 识别 `/ja/search`，用「コーヒー」和「緑茶」分别试跑。每站检查两个关键词、明确空结果、隐藏链接过滤、密码框出现后不再导航。流程中途在卡片与列表之间切换，旧版应报告布局变化，重新识别后需用两个关键词验证新规则。首站应有十五次文档请求，另十站各十四次。首次试跑之后换词，公开结果保持不变，只替换一条标明赞助的链接。检查后台拒绝本次试跑，验证进度仍为一次。再用没有结果的词试跑，仍不能通过。下一次返回不同的公开结果才能完成验证。换版后读回上一版，各站有两次试跑成功、一次结果重复、一次没有结果。首站额外一次慢加载超时计入试跑失败。最后两站各有一次入口变更计入拦截。验证后单次搜索的空结果另计一次成功。最后将同一路径改成 POST 表单，必须冻结规则，再次发起搜索也不得导航。

[临时业务库](search-service.mjs)使用实际的 FastAPI 私有路由和执行窗口登记。脚本在导航许可之前停用技能，应有零次新增网页请求。在检查加载状态之前或在读取结果之前停用，均应有一次新增请求。三种情况下都不得提取结果，恢复后只能手动发起新任务。面板、重新选择和旧窗口失效另由 `worker.test.tsx` 与 `tests/plugins/test_operations_search_lessons.py` 验证。上述测试不代表打包版 Electron 的完整联调或真实站点兼容性。

在首页探索和已验证的搜索中，脚本还会在第一次检查后插入私信区域，保持地址不变。许可返回后应停止，不能产生新的结果页请求。移除该区域后应可重新尝试。两种结果布局都含隐藏链接和透明父元素下的链接，只能返回可见结果。停用发生在导航前时只允许首次检查，发生在检查加载状态前时允许两次原页面检查。读取前停用时，另允许检查加载状态，不能提取结果。

探索和首次试跑时，十三个测试页面都先显示带 `aria-busy` 的旧链接。收到加载状态检查后异步替换列表。核对未取旧链接的 `href`，仍能完成换词验证。另让首站一直处于加载状态，检查停止后技能保持一次试跑成功的进度，下一次可由用户重新发起。

再次换词时，十三站均不设置加载标记。公开链接先指向旧结果，160 毫秒后改为中间结果，430 毫秒后才显示与首次试跑相同的结果。核对旧链接和中间链接的读取次数均为零，服务端应拒绝重复结果。下一次试跑先展示空容器，720 毫秒后才出现明确的空结果，检查没有误报布局变化。脚本继续复用原有请求和试跑计数。

## 六站跨平台发布

设置 `HERMES_PYTHON` 指向独立测试环境，在项目根目录运行 `node evals/operations_platforms/site-publications.mjs /本机路径/ffmpeg`。需要本机 Chrome 和带 libx264 的 FFmpeg。Mac 空闲时可在命令前加 `caffeinate -i`。脚本只生成用于验证上传的无声纯色视频，在断网 Chrome 拦截所有站点请求。使用临时业务、FastAPI 私有接口、真实队列和压缩后的执行器，原生电源日志使用替身。校验旧端拒领、预填保护、文档替换、改文、换号、两类编辑区、图片和 MP4 上传、原作品计数、回执丢失后只读核对。应有六次提交、十二次分步许可、六次扣额、六份计数，结束后没有暂存视频。合成页面不能证明真实平台兼容性。

六站联测还会先运行编辑器只读检查，覆盖已有输入、仅有新建入口、图片扩展名不兼容和 MP4 可用。确认检查阶段没有输入、申请发布许可或扣减发布额度。丢失回执场景按明确授权使用模拟到期时间驱动真实调度器，核实分发总览中待处理记录由一项变为零，原作品只提交一次。模拟时钟不计入长测。

在项目根目录用独立测试环境运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_approval_rollback.py`。需要本地保留提交 `4ec5f0efa4`。四个隔离进程依次执行旧版建排期、升级后接管并交还、回退、再升级。已确认排期与原图引用应保持不变，跨版本的旧确认和重复请求被拒绝，全程不触发发布命令、写入许可或扣额。回退到旧版时请先关闭旧窗口，旧版本身没有本次接管保护。

### 在 Mac 测试包里核对分发

使用从本地提交构建的 arm64 应用。将 `NEW_APP` 指向解压后的应用，`BUILD` 设为对应仓库可解析的完整提交编号，`FFMPEG` 指向支持 libx264 的本机程序。保持演练窗口在前台。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_distribution.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')" --ffmpeg "$FFMPEG"
```

脚本用包内插件创建独立的业务、稿件和合成登录记录，在临时用户目录内启停包内网关。运营网页分区只提供本地页面，其他站点走不可用代理。通过「内容 → 待审核」勾选五个图文站点和一个视频站点，分两次检查和批准。检查阶段不能跳到编辑页或新增提交。核对每站点击一次，分发历史展示六条已核实记录。退出后用包内 Python 独立检查账号、公开计数、许可、扣额和采样数量。此演练不验证实站登录、真实平台上传或公开发文。

对于支持跨站选题反馈的包，追加 `--feedback`。核对六站分别显示，给微博选择「换个角度」，给抖音选择按 24 小时点赞数调整。返回微博分发记录后退出。用包内解释器核对下轮选题只收到微博方向，抖音首次计数不能充当 24 小时样本。

## 五站定时收件

在仓库根目录设置 `HERMES_PYTHON` 指向独立测试环境，执行 `node evals/operations_platforms/scheduled-inboxes.mjs`。需要本机 Chrome。脚本使用临时目录、私有接口、真实队列和断网浏览器，向五个站点提供合成页面。两个调度时段分别新增七条和零条通知。使用本地模拟模型核验三站拟稿，每条请求只包含评论和空白补充事实。第二轮没有新增调用。默认验证去重、来源范围和零输入、零提交，无法证明实站兼容性。

加 `--reply` 后在五个合成页面分别复核一条草稿、单独批准，通过桌面执行器和后台一次性许可写入，模拟丢失抖音回执后只读核对。预期五次输入、五次点击、五次扣额。帐号、网页和回复均为夹具，电源日志使用模拟接口。Mac 长时间空闲时可在命令前加 `caffeinate -i`，仅在测试进程存活期间防止空闲睡眠。

## 搜索结果与公开正文

### 搜索候选和预约改版报告

在测试环境运行 `scripts/run_tests.sh tests/plugins/test_operations_search_drift_window.py`，再执行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/search_drift_window_rollback.py`。需有本地基线 `e3a87f1aa0`。四个进程交替加载旧插件和当前插件，共用临时业务。模拟预约时钟，验证原窗口租约仍有效时，超过预约执行期限的报告不能冻结搜索和正文。回退后原票不能再用。另行确认的第二组预约在时限内报告改版时，应冻结规则并清除剩余许可。

上方 `search.mjs` 的十三组合成页面会保持地址、布局和结果条数不变，仅替换一条公开链接。确认应失败且不写入规则，不产生新访问。还原页面后重新核对。桌面交互另见[确认回归](../../apps/desktop/src/plugins/operations/search-confirmation.test.tsx)。

### 正文示范确认前复核

在项目测试环境运行 `scripts/run_tests.sh tests/plugins/test_operations_article_recheck.py`，再执行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/article_layout_rollback.py`。保留本地基线 `2e4f7f4cb2`。八个进程交替加载原版和当前插件，共用临时业务。基线先验证一套正文规则，再由新版尝试替换。旧插件不得采纳第一份候选、完成新版复核或使用复核后的短时凭据。回到新版确认时，新规则仍须再试两篇，原版保留在历史中。复核和确认沿用真实五秒期限，超时不能算通过。

另用下方的 `article-receipt.mjs` 在拦截的 Chrome 页面完成演练。首次识别后保持当前网址，分别替换文章容器、插入密码输入框，检查两次均未保存。移除敏感控件后重新示范，确认一次，新版试跑次数从零开始。

### 正文保存断线后的只读核对

在项目测试环境运行 `scripts/run_tests.sh tests/plugins/test_operations_article_receipt.py`，再执行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/article_receipt_rollback.py`。保留基线 `8630afc7ef`。六个进程交替加载旧版和当前插件，使用临时业务与合成公开文章，禁止联网。

1. 旧版验证搜索与正文步骤，确认保存一篇文章。新版不能用缺少回执的旧记录推断本次提交成功。
2. 新版独立预览并确认同一篇文章，模拟保存响应丢失。回退后尝试重用凭据，旧版必须拒绝重复保存。
3. 再升级后重复只读核对同一回执。旧版随后开启新预览，新版不得重新使用已被替换的回执。

每步核对来源、采集额度及原观察记录。最终应有一条来源、一次采集扣额、一条搜索观察和两条获确认的阅读观察，未确认的预览不计入。另见[桌面断线测试](../../apps/desktop/src/plugins/operations/article-receipt.test.tsx)。

在已准备好项目测试环境、桌面依赖和 Chrome 的本机，用 Node 22 运行 `HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/article-receipt.mjs`。只拦截 `receipt.example` 的合成页面。在真实入库成功后模拟响应丢失，核对客户端请求顺序、回执字段、来源编号和网页访问次数。

### 离线网页识别与隐私检查

隐私回归使用合成数据。搜索演练在真实输入框关联的说明中放入「認証コード」，检查入口识别被拒、值读取次数为零且没有结果页请求。正文演练对三种布局和两种路径插入不同语言的密码、验证、支付和私信标记，要求嵌入页只返回空结果。移除标记后还要能识别版式变化。

运行 `scripts/run_tests.sh tests/plugins/test_operations_lesson_privacy.py` 执行独立的后台检查。测试给出与合成敏感内容完全匹配的预览摘要，私有接口仍须拒绝入库。之后保存一篇正常原文，核实被拒的标记未出现在两份 SQLite 库的逻辑记录、测试日志、业务备份清单和同一主题的动作诊断中。测试不涉及第三方浏览器历史、系统截图或已删除的磁盘内容。

使用上文相同的测试环境，在仓库根目录运行以下命令。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/article.mjs
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/article.mjs --article-open
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/trial-sightings.mjs
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/trial_sighting_rollback.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/trial_sighting_rollback.py --early
```

`--article-open` 单独运行正文演练的最后一组，不需要手机。临时业务在日语社区栏目完成教学和回退，再收到一条合成分享。检查公开搜索仅列出所学栏目下的 4 个候选，排除同编号论坛文章和广告。将候选改成下载控件时，核对须在导航前中止。恢复正常链接并重新确认后，只观察到一次详情页请求。打开结果不返回预览，下一次明确预览无需重新访问页面。

[试稿同文线索回退](trial_sighting_rollback.py)需要本地 Git 中的 `3e7c0b0f8e` 提交。三个独立进程先在开发版准备候选，再用该提交归档的旧插件尝试登记，最后回到开发版。旧插件应能读出待核对交接，但不能把候选网址当作手填确认。回到新版后只登记一次，始终没有外发命令。已核对同一提交的本地预览包时，可追加 `--legacy-app /绝对路径/营运智能体.app`，用包内运行时替代源码归档。

追加 `--early` 改用 `c434aef98d`，也可指定对应的已验签应用。兼容演练在旧版创建另一日期的同文副本，尝试取稿和人工登记。两者都应被新版本写入主题库的防重规则拒绝，原交接仍能在新版登记一次。早期程序没有交接内容摘要，回退时只按原存储文本比较。

[交接后的同文线索](trial-sightings.mjs)使用独立临时目录、合成的手机网址摘要和正文教学记录。离线 Chrome 加载工作台与手机面板，先检查链接未预填，再选用网址、确认账号和日期。分别在进行中和停止后测试正常返回与登记响应丢失，四轮均须只登记一次，刷新读回同一条记录，不新增执行命令和许可。使用本机 Chrome，无需手机或登录。

[正文演练](article.mjs)将压缩后的桌面读取器连接到独立的 FastAPI 和临时资料库。在 Chrome 中验证主区域、普通文章、页头与正文分区三种布局，分别走 `/post/` 和 `/ja/post/`。分区样本的标题在 `article > header > h1`，段落在同一文章中唯一的 `section[itemprop="articleBody"]`，桌面测试另覆盖 `div`。第七轮改用日文纯文字分区标题，验证相邻推荐链接无法获得正文教学许可，结果区文章仍能示范、试跑和确认入库。第八轮在「帖子」和「笔记」两个列表中选择笔记，检查帖子中的链接没有取得正文示范许可。第九轮从 `/ja/community/posts/find` 的可见搜索表单进入栏目结果。社区与论坛各有一个编号为 `public` 的结果，检查打开论坛链接时不能复用社区正文规则，返回社区后能读取、确认入库并核对试运营记录。

单独运行以下命令验证正文协议 3。第一条使用离线 Chrome，对五种新增版式分别走普通路径和日文目录，共十组。示范与两个试跑只应返回版式，用户确认预览后才能保存。用另一种同样支持的布局替换原文后，检查只返回版式变化且旧规则暂停。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/article.mjs --positions
"$__HERMES_TEST_PYTHON" evals/operations_platforms/article_rollback.py --positions
```

第二条使用 `13b077351c` 的旧后台，也可追加 `--legacy-app "$OLD_APP"` 指向该提交的已验签应用。新版验证主区域页头和标记正文后，旧后台只能从历史恢复已知的原布局。回到新版后能找回新版式，但不能恢复验证进度、读取旧搜索结果或产生扣费。

默认离线模式另在准备阶段结束时取消原许可，确认嵌入页只返回了状态。之后在不标记加载状态的页面替换段落，分别于 160、430 毫秒更新文字，检查旧正文被读取的次数为零。核对署名时也延迟替换作者链接和发布时间，要求能核实两项差异，且没有打开作者链接。

不带 Android 参数运行时，六组演练还会在临时主题中[登记试运营样稿](trial_web.py)。加载中的旧内容不能返回预览。先核对同文，再在本地页面修改一个段落重新核对。检查两次结果都能从工作台样稿和手机连接面板读回，重放相同确认会被拒绝。此时资料、采集扣次和发布许可都为零。最后单独预览并确认入库。该流程以合成手机请求准备记录，不要求连接手机。

同一批演练还会单独请求署名和发布时间核对。以登记日期在主题时区的午夜为基准，分别测试相同的时刻、前一秒、两个冲突标记。核对另一个作者标识和重复署名。检查未打开作者链接，复查回执无原始账号、标题和正文，核对后正常的独立入库仍可用。

每组先登记一条合成收藏读数并生成一条引用它的周判断。文字、署名或日期出现差异时，核对经营研读的可用指标中没有这条记录。作者和时间标记重复时仍不解除，单独重验一致后允许读数重新进入分析。全程保持一条原始读数，旧周判断不自动生效。

每站从搜索开始，使用一篇文章示范、两篇文章试跑、第四篇文章预览并确认入库。检查示范和试跑只返回结构、保存前请求体不含标题或正文、读取没有产生网页请求。敏感内容返回空结果，版式变化冻结正文且保留搜索。所有站点请求在本地拦截。更多换页、撤权及额度用例见[桌面读取测试](../../apps/desktop/src/plugins/operations/article-reader.test.ts)和[私有接口测试](../../tests/plugins/test_operations_article_lessons.py)。

### 正文许可跨版本回读

不连接手机时，可用下方命令在 Chrome 中运行栏目正文回退、重新验证及手机线索长期复用。使用合成的网址摘要，手机线索对应已在网页保存的资料。加入长期素材时丢弃一次响应，重新核对及取消后，回到原搜索结果继续验证打开与预览。模拟器复测见[栏目文章与双机分享](android-lab/README.md#栏目文章与双机分享)。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/article.mjs --article-open
```

`article.mjs --article-open` 还会将确认入库的文章交给训练室选材预览，核对资料编号、站点、标题和节选，确认没有发生第二次采集扣次、模型调用或长期复用。

普通离线 [Chrome 正文演练](article.mjs)最后一组还会在日文社区栏目模拟两次改版。预期只有完成过验证的历史步骤可以恢复。选择最早的分区正文后，旧搜索结果失效，重新搜索并在原栏目验证两篇文章后可预览。

在仓库根目录使用项目测试解释器运行[双进程演练](article_rollback.py)。默认提取本地 `c434aef98d` 的运营插件。若已解压且核验该提交构建的 v0.4.0 Mac 预览包，可将 `OLD_APP` 设为其中的应用路径，第二条命令会使用包内解释器与后台。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/article_rollback.py
"$__HERMES_TEST_PYTHON" evals/operations_platforms/article_rollback.py --legacy-app "$OLD_APP"
"$__HERMES_TEST_PYTHON" evals/operations_platforms/article_rollback.py --scheduled
```

追加 `--scheduled` 后会按真实时钟再等一个预约时间，期间保持原测试窗口心跳。旧程序应拒绝导航、等待、观察和最后回执。新版使用原许可逐步核对并且只完成一次。可与 `--legacy-app` 同用，该项只核对接口与旧版数据兼容性。 新版还要从这次结果找到旧版已保存的文章，分别确认加入、撤销长期复用，同时拒绝由旧版代为提交和重放原确认。

在新版搜索中选择已入库的结果，检查旧版不能发放单篇打开许可，许可发放前后均不能把打开编号当成正文读取编号。新版确认到达后，原搜索不能再取得打开许可，资料数和扣次不变。

演练还会让旧程序重新示范版式，检查新版能读取被替换的已验证步骤。旧版拒绝按编号回退。新版回退后旧程序也不能复用旧搜索结果。最后由旧版删除正文规则，新版检查历史已清空，原有资料和额度记录保持不变。

两个读取器在申请五秒许可前都已启动，共用临时业务、合成登记和同一个执行窗口。让旧后台分别在新版复核前后提交正文结果，再提交未复核的署名结果。三次都应拒绝。回到新版完成核对，确认没有产生资料、采集扣次、外发命令或写入许可。最后在旧版重新预览并明确确认，回到新版只应有一条资料和一次扣次。只运行插件和本地存储，不启动桌面或网关。

## 经营决策中断和调用次数对照

在已激活的仓库根目录运行

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/decision_pair.py
```

从同一份临时业务、主题和待办分别启动归档 `95b6991ddc` 和当前插件。运行真实的决策会话与本地确定性模型响应。覆盖第一次响应时改目标、第二次响应时撤回经验和成功改排。前两组的中断日志符合预期。脚本逐次核对消息前缀、工具、调用和用量回执，并确认待办内容、修订和最终状态一致。网络关闭，不使用真实模型或账号。

## 旧版补录后的经营判断复核

在已激活的仓库根目录运行

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/metric_rollback.py
```

脚本在隔离目录交替加载本地 Git 归档 `71a870ce80` 和当前源插件，禁用网络。用一个业务验证旧版采纳日报经验、补录后升级、暂停过时排名与周判断、人工重新核对、回退后重复导入与再次更正。用另一个独立库验证仅有经营重点缓存时，咨询数更正后会按新读数重新计算。第三个库在升级前删除经验，升级再回退后更正排名并重新出报。十步演练还覆盖升级后删除、旧版重报和再次升级，均不得重新创建已删除的经验。不会提交外部动作。演练不使用实际经营数据。

## 同址长文更新的请求对照

在已激活的仓库根目录运行

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/organization_pair.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/organization_rollback.py
```

脚本在临时配置中建立同一组业务和主题，分别从相同初始副本运行本地 Git 归档 `d42adec6dd` 与当前版本。使用合成九段手册和本地确定性响应，运行实际读取、分段、归并、计费预留与回执查询，禁用网络。核对发出的请求内容、模型调用数、全部分段顺序、分类字段与当前来源归属。共八次采集，包含同一网址连续两天内容相同、第三天局部修改的情况。未改动当天核对整篇复用、零次调用和空用量记录。输入按消息正文字符计数，真实 Token 和金额未测。

第二条命令在同一临时业务中交替运行新旧插件。先由旧版整理，升级后首次修改重做所有批次，再次修改只重做变化批次。回退到旧版复用整篇，再升级仍能复用原分段。若由旧版写入了新的分段，升级后重新处理这些缺少输入依据的分段。每一步都重新核对前几天的分类、分段和写作引用，禁止产生平台动作或写入许可。

## 长文分批边界变化与回退

在已激活的仓库根目录使用测试解释器，需有本地提交 `4c83ddd2b9` 和 `d42adec6dd`。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/organization_batch_pair.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/organization_batch_pair.py --before-groups
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/organization_batch_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_organization_batches.py
```

前两次对照使用相同的 13 版合成手册，各有 17 到 19 段。默认基线已能按当前分组复用，`--before-groups` 切换到尚未复用分段的早期实现。引号较多的配置示例会改变序列化请求长度。样本还覆盖追加、删尾、两处局部修改、题名变更、整篇移位和全部重写。固定各版采集时间，逐一核对调用次数、完整覆盖、各段字段、汇总请求和实际交给写作流程的依据。用量缺失时不估算费用。

第三条命令在独立业务库中交替加载本轮起点和当前插件。旧版产生不带位置列表的检查点，新版调整首段后保留相同的后续批次，再由旧版编辑末段。重新升级并重启后，检查此前各版结果和引用未变。禁止联网和平台操作。

## 执行回执与批次对照的跨版本回读

### 采集、选题、创作和发布核验

从仓库根目录运行[专用 Agent 闭环回归](../../tests/plugins/test_operations_agent_journey.py)和[四进程演练](creative_receipts_rollback.py)。演练需要本地提交 `923d642f52` 和项目测试环境。

```sh
scripts/run_tests.sh tests/plugins/test_operations_agent_journey.py tests/plugins/test_operations_run_outputs.py tests/plugins/test_operations_topic_value.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_receipts_rollback.py
```

回归使用临时业务、真实会话和本地模型传输。采集工具取回合成资料，整理与选题按原来源编号衔接。确认实拍后生成短帖。人工审核前不能发布，排期到期后只给一份写入许可。网页回执先报告已提交，重开后第一次只读核对未确认图片，不得进入已核实反馈。第二次核对一致才可记录指标。重复保存同一读数不能重复入库，下一轮选题可参考本人确认的方向，原手选题保持不变。未实际发布或使用真实账号。

四进程演练先使用旧插件保存创作卡候选，再由新版复用、核对数量并手选。回退和重新升级时检查原统计及选题不变，旧版缺失的回执不补写。

### 原批次统计回退

准备项目测试环境后，在已激活的仓库根目录运行

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/receipt_rollback.py
```

脚本从本地 Git 取出 `38ee2beb09` 的运营插件，与当前工作树交替运行。每一步都使用独立解释器和同一临时配置，子进程禁止联网。合成预留和用量回执验证旧库无产出快照、新版核对、旧版回读和编辑、再次升级及评分下降时的保护。没有运行真实模型、使用真实账号或替换本机安装包。

## 双主题日结恢复

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/daily-close-recovery.py
```

[日结演练](daily-close-recovery.py)在临时配置中建立 UTC 和上海时区的两个主题。第一个进程写入报告、详情及本地提醒后在事务提交前退出，第二个进程在提交后、回报执行结果前退出。等实际租约过期后，两个全新进程先后运行调度和核对。应只补第一份报告，第二份沿用原快照。每个主题只有一条日报提醒。检查无网页命令、业务动作或模型调用。运营日期由脚本指定，不计入七天时长。

## 跨天调度、接管和回退

在仓库根目录用独立测试环境运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/overnight_dispatch.py`，需要本地基线 `584c911201`。五个独立进程交替读取同一个临时业务库，使用合成评论和模拟的睡眠、唤醒与次日工作时段，不访问真实账号或模型。

1. 旧版为一条评论发放一次提交许可，保留未回执的命令。另两个主题分别留下中断的日结和已保存的日报。
2. 新版等待唤醒稳定，再对评论主题持有 SQLite 独占锁。另两个主题应完成补报或核对已有快照，每份日报只留一条提醒。
3. 解锁并重启后只核对原评论。从同账号的另一主题人工接管再交还，原核对不得自行恢复。进入工作时段，新执行窗口通过真实轮询领取登录检查，返回身份不明，评论阶段须暂停。
4. 回退到旧版接收原命令的迟到回执，再升级核对原日归属、调度恢复时间、一次写入许可和一次扣额。确认账号和平台身份占用均已释放。

## 连续运行与中断对账

在仓库根目录用项目测试环境的 Python 运行。下面两种运行方式任选其一。短测默认 60 秒。每次启动都在临时目录内新建独立的 Profile 和运行目录，第一行输出保存路径。`--parent` 可指定已有的本机目录。复核时将命令里的路径换成原输出路径。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/soak.py --seconds 110 --interval 1
"$__HERMES_TEST_PYTHON" evals/operations_platforms/soak.py --week
"$__HERMES_TEST_PYTHON" evals/operations_platforms/soak.py --report /path/to/operations-soak-run
```

- [启动器](soak.py)先运行中断恢复与 v0.3.0 读取检查。七天模式要求插件、验收和写入样本已提交，使用该提交中运营插件的独立快照。共享运行时与 Python 环境沿用本机版本。随后限制进程的网络访问与外部命令，每 10 秒执行一轮，间隔可设为 1 至 30 秒。可用空间低于 1 GiB 停止。
- [实际工作负载](soak_workload.py)使用运营调度器、日报、SQLite 和三个并发模拟执行窗口，每轮领取并回报一项账号读取。每个真实运营日单独预留和重复结算合成的 7 Token，验证退出登录拒发许可、人工接管后离线重开和主动释放。睡眠仅在另一隔离库注入调度时钟差。发布演练用测试稿、一次性许可与本机套接字对，接收方先落盘再关闭连接。业务重开后核对迟到回执，禁止再次提交。无真实平台、模型请求和付费调用。
- [对账](soak_evidence.py)重新读取逐行落盘的 `journal.jsonl`、回退凭据、接收端记录和业务库，不依赖汇总文件。序号与校验链用于识别缺行、损坏与拼接。以首尾成功轮次之间的系统时间与单调时钟较小值计时。时钟回退、两种时差相差 10 秒及以上、相邻轮次间隔超过 60 秒和三倍设定间隔中的较大值均不能作为连续证据。延迟样本不足 100 条不展示 P95。
- `--report` 退出码 0 表示运行结束且证据一致。未结束、中断或证据不足返回非零。中断后按新进程单独计时。只有满 168 小时、实际跨过七个预算日边界且凭据完整时，`eligible_for_week_review` 才能为真。进程是否还在运行须另外核对任务句柄。此结果只覆盖受控后端。实际设备断线、真实系统睡眠、平台网络、桌面长时间运行、安装包回退和正式发行均需独立验收。

七天验收应使用 `--parent` 指向不会被系统清理的本机目录，并保留完整运行目录。预检查的子进程输出直接写入 `rollback.log`，预检查失败时也能查阅。每轮开始前、写入轮次和正常结束前均核对时钟。失败时，`--report` 返回非零，`failure` 包含异常类型、阶段和最后一次时间差。旧日志缺少阶段时显示 `unknown`。仅当日志已明确失败时才允许在缺少回滚文件时输出诊断，标记 `rollback: missing`。凭据内容不匹配仍会拒绝读取。

## 旧窗口退出后的账号恢复

在仓库根目录用项目测试解释器执行以下命令。需要本地包含 `1992246c0c` 的 Git 历史。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/window_loss.py
scripts/run_tests.sh tests/plugins/test_operations_read_endpoints.py tests/plugins/test_operations_write_attempts.py
```

第一个进程从原版 Git 归档加载运营插件，登记一条合成的未决评论，领取只读核对后退出。第二个进程用当前代码打开同一临时业务，先验证心跳有效期内不能提前接手。实际等待 15 秒心跳到期，重新轮询，检查只读占用释放、评论仍待人工核对、计费一次、新登录检查能领取，迟到的核对结果不影响新任务。两轮进程都仅访问临时资料，禁止网络连接。原版进程使用当前测试 Python 和共享依赖，不启动真实桌面或浏览器。

## 多终端轮询与主题轮转

在仓库根目录使用项目测试环境运行。基线从本地 Git 提交 `22d6c749fa` 读取运营插件，工作树和日常业务数据保持不变。每个命令独立执行。为减少干扰，请勿同时运行其他压测或回归套件。

```sh
for mode in "" "--load" "--paced"; do
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py --baseline $mode
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py $mode
done
scripts/run_tests.sh tests/plugins/test_operations_poll_fairness.py
```

默认比较 1、4、8 个主题与 1、2、3 个模拟桌面终端的连续空闲轮询。每组预热两轮后测 112 轮，使用实际 SQLite 和账号轮询函数。各终端在本轮同时进入，最后一个窗口返回后开始下一轮。`--paced` 按桌面两秒节奏测 8 主题和 3 终端，包含周期复查，每次约需四分钟。`--load` 给每个主题一个只读账号检查任务，热门主题每次获服务后立即补一个任务，其他主题每过两轮完整轮转各补一个，回执使用合成的未登录状态。每轮只允许一个领取成功。

[本机测试记录](poll-results.json)中时延以毫秒计，分位数取向上取整的样本位置。队列等待从入队调用返回到领取方收到命令，冷门主题等待轮数含获服务的当轮。连接数按每次轮询实际调用 SQLite 连接的次数统计。写锁时间是每次轮询所有 `BEGIN IMMEDIATE` 语句的耗时之和，含语句本身的开销。CPU 计入整个测试过程中的入队与回执，常驻内存取本进程每轮结束时的最大观测值。该探针不含 HTTP 路由、页面渲染、真实设备与平台网络往返。

### 2027 年 1 月 1 日领取事务对照

[本轮九组负载记录](poll-claim-results.json)比较 `30677044e2` 与本次修改。两次独立运行同一 `poll-matrix.py --load`，原版使用脚本的归档加载流程，基线指定为上述提交。保留脚本默认的历史基线。每版 2,016 次轮询、1,008 次任务领取及回执，各主题分配次数一致。8 主题、3 窗口下，单次轮询 P95 从 89.105 毫秒到 88.239 毫秒，平均 SQLite 连接数从 11.08 到 10.75。热门主题完成 63 次，其他主题各 7 次，最长等待 8 轮。这里只测同机隔离业务库的只读队列，不能据此推断真实平台时延或连续运行稳定性。

### 2026 年 12 月 20 日本机对照

下表选取 8 主题、3 终端。每列版本的每种场景都测了 336 次轮询。每轮最多领取一个账号命令。基线与本次代码在同一台机器分开运行。

| 观测项 | 基线 `22d6c749fa` | 本次 |
| --- | ---: | ---: |
| 2 秒间隔空闲轮询，平均每次连接数 | 91.00 | 9.05 |
| 2 秒间隔空闲轮询，P50 / P95（毫秒） | 453.35 / 472.72 | 20.59 / 113.98 |
| 2 秒间隔空闲轮询，进程 CPU 时间（秒） | 102.43 | 7.16 |
| 2 秒间隔空闲轮询，观测常驻内存峰值（MiB） | 99.67 | 92.86 |
| 有负载时，平均每次连接数 | 90.45 | 16.38 |
| 有负载时，轮询 P95（毫秒） | 423.60 | 115.98 |
| 有负载时，队列等待 P95（毫秒） | 3335.00 | 904.46 |
| 有负载时，写事务开始耗时 P95 / 最大值（毫秒） | 18.23 / 30.13 | 16.59 / 49.60 |
| 冷门主题最长等待轮数 | 10 | 8 |

两版在这组负载中都让热门主题执行了 63 次，其余七个主题各 7 次。新版轮询和队列等待的 P95 下降，最慢一次写事务开始耗时仍高于基线。连续空闲轮询可以全部命中缓存，因此实际成本应优先参考包含周期复查的两秒间隔组。该结果不能外推为真实设备吞吐量或七天稳定性证明。

### 轻量包内的 HTTP 轮询

#### 比较两个构建

把 [优化前](../../docs/architecture/05-acceptance.md#手机操作确认和教学清理)和[优化后](../../docs/architecture/05-acceptance.md#轮询与回执优化)的两份 ZIP 分别解压到独立目录。将 `BEFORE_APP` 和 `AFTER_APP` 指向各自的「营运智能体.app」。核对两个包的摘要与签名后，从仓库根目录依次测量，避免并行运行其他性能测试。下例把输出写入新的临时目录。

```sh
out="$(mktemp -d)"
measure_poll_build() {
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
    --http-app "$1" --built-from "$2" --http-case all --load > "$out/$3.jsonl" &&
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
    --http-app "$1" --built-from "$2" --load --rounds 1120 >> "$out/$3.jsonl" &&
  for pass in 1 2; do
    "$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
      --http-app "$1" --built-from "$2" --paced >> "$out/$3.jsonl" || return 1
  done
}
measure_poll_build "$BEFORE_APP" 3c5f29ed8c51105ed1d9f5999cf2abc471289a70 before &&
measure_poll_build "$AFTER_APP" 296e82f61e8ce44f1c716ed8b94b5a79cc7f3c35 after &&
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll_evidence.py "$out/before.jsonl" "$out/after.jsonl"
```

`--http-case all` 分别测量 1、4、8 个主题与 1、2、3 个客户端的九种组合。各组合重新建立临时配置，同一组合内连续测量空闲和积压阶段，每阶段 112 轮。用 `--http-case 4x2` 可单测四个主题和两个客户端，默认组合是 `8x3`。如果只有一个主题，不计算低频主题的等待轮数。

每个构建输出 22 条记录，包括九组空闲和积压对照、长负载及其预热后的空闲阶段、两轮独立的两秒间隔复测。每轮定时采样约四分钟。复测额外按单次请求打开的 SQLite 连接数分组，给出组内次数、中位数和最慢请求。分组在计时结束后计算。

本次留存数据在同一台电脑上按场景先后测试两个包。第一轮两秒空闲测试先测新版，第二轮交换顺序，第二轮增加连接分组。两个包均有 37 次请求各多开 64 次数据库连接。九组积压时每次轮询少开 3 次，回执少开 2 次。完整结果及波动见[验收表](../../docs/architecture/05-acceptance.md#三个客户端与八个主题的轮询)。

也可直接对照留存的[优化前数据](poll-http-before.jsonl)和[优化后数据](poll-http-after.jsonl)。[校验程序](poll_evidence.py)先检查两份输入的场景、提交、鉴权、时延分位数、轮询总数、连接数、各主题服务次数及回执，再输出逐组对比。不完整或混入其他构建的记录会被拒绝。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll_evidence.py \
  evals/operations_platforms/poll-http-before.jsonl evals/operations_platforms/poll-http-after.jsonl
scripts/run_tests.sh tests/evals/test_operations_poll_evidence.py tests/plugins/test_operations_worker_http.py
```

#### 周期复查与旧版写入

把 `NEW_APP` 指向[减少主题初始化连接后的应用](../../docs/architecture/05-acceptance.md#主题初始化与周期复查)，`OLD_APP` 指向原版 `1992246c0c`。沿用上方函数和临时目录，或直接比较留存的[上次数据](poll-http-after.jsonl)与[本次数据](poll-http-sweep.jsonl)。

```sh
measure_poll_build "$NEW_APP" cfcb77a33f929c6931569a8abb54f0a86913fd97 sweep &&
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll_evidence.py "$out/after.jsonl" "$out/sweep.jsonl"
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
  --http-app "$NEW_APP" --built-from cfcb77a33f929c6931569a8abb54f0a86913fd97 \
  --legacy-app "$OLD_APP"
```

[混合版本演练](poll_legacy.py)单独运行。旧包先打开临时业务库，等新版三个客户端预热八个主题后写入一条账号检查。程序确认旧版写入没有更新仍有效的排队提示，随后在另一主题用新版写入第二条检查。新版任务应在第一轮被领取。每两秒轮询一次，旧版任务应最迟在五秒复查期结束后的第一轮被发现。最后核对两条回执的归属、无重复派发、没有外部动作或写入许可。等待时间从旧进程完成入队算到客户端收到命令，只代表这次演练。

#### 单个构建的长负载和定时空闲

在 Apple Silicon Mac 上使用上方优化前的构建。将 `NEW_APP` 设为解压后「营运智能体.app」的完整路径。从仓库根目录依次运行两条命令。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
  --http-app "$NEW_APP" --built-from 3c5f29ed8c51105ed1d9f5999cf2abc471289a70 --load --rounds 1120
"$__HERMES_TEST_PYTHON" evals/operations_platforms/poll-matrix.py \
  --http-app "$NEW_APP" --built-from 3c5f29ed8c51105ed1d9f5999cf2abc471289a70 --paced
```

[HTTP 演练](poll_http.py)检查构建提交及包内运行时路径。使用包内启动器停止临时配置的网关，再在同一环境加载打包的桌面 API。Uvicorn 只监听 IPv4 回环地址的临时端口，仅转发轮询与回执两条 POST 路由。先核对两条路由都拒绝无会话令牌请求。演练结束后关闭连接、停止临时服务、删除演练目录。应用的后台定时任务、WebSocket 和真实平台均未启动。

三个客户端各用独立连接，并发轮询同一账号的八个主题。每组预热两轮。`--load` 先在同一份业务库执行 112 轮连续空闲轮询，然后加载 1,120 轮任务。每轮只允许领取一个合成账号检查命令。第一个主题持续补入，其余七个每 16 轮各补一条。若任何冷门任务等待超过八轮、命令或回执归属不符，或出现外部动作或写入许可，脚本会报错退出。`--paced` 独立测量两秒节奏下的空闲表现。

输出每个阶段的 JSON。轮询、排队等待、回执往返和写事务起始耗时以毫秒计。轮询连接次数与写锁等待通过请求上下文跟踪，包含路由和线程池内的 SQLite 调用，不含回执请求与造数。CPU 时间及常驻内存包含同一进程的三个客户端和测量代码，峰值为逐轮采样最大值。模拟终端数和复用的 TCP 连接数分开统计。

本次 [Apple Silicon 本机数据](poll-http-results.json)来自提交 `3c5f29ed8c` 的 ZIP 运行时。三组都复用了三个独立 TCP 连接。下表只统计轮询请求。

| 场景 | 请求数 | 每次轮询打开 SQLite 连接数 | 轮询耗时 P50 / P95（毫秒） | 写事务起始耗时 P95（毫秒） | 进程常驻内存峰值（MiB） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 连续空闲 | 336 | 7.00 | 24.20 / 31.90 | 11.07 | 184.81 |
| 持续积压 | 3,360 | 21.38 | 112.21 / 148.50 | 16.61 | 187.08 |
| 两秒间隔空闲 | 336 | 14.05 | 52.50 / 145.47 | 12.11 | 185.22 |

负载阶段，热门主题领取 630 条命令，其余七个主题各领取 70 条。最长等待八轮，队列等待 P95 为 1,259.14 毫秒。全部 1,120 份回执与对应命令、主题和执行器一致，回执往返 P95 为 18.03 毫秒。短间隔空闲组命中缓存较多，估算日常开销应参考两秒组。此测试没有覆盖三台物理设备、跨机网络或一周内的持续争用。

## 模型预留和中断恢复

在仓库根目录用项目测试环境运行。脚本只使用临时配置和本地构造的用量凭据，不请求模型服务。

```sh
scripts/run_tests.sh tests/plugins/test_operations_budget_receipts.py tests/plugins/test_operations_recovery_gaps.py
"$__HERMES_TEST_PYTHON" evals/operations_platforms/budget-recovery.py
```

前三个进程分别在预留后、两次提供方尝试均已记录后、第二次尝试仍在运行时强制退出。重启后应有 3 次预留、25 个已知 Token 和 2 条用量待核对记录。第四个任务模拟跨过核对时限，补入 17 个 Token，再重投三次。重开后应保持 4 次预留、42 个已知 Token、2 条用量待核对和一笔模拟金额。超时通过注入核对时间验证，未实际等待六分钟。

## 新旧桌面执行端交叉验证

在仓库根目录用 Node 22、项目测试 Python 和本机 Chrome 运行[执行端兼容演练](worker-versions.mjs)。本地 Git 需要保留 v0.3.0 的提交 `1992246c0c`。脚本只解包本次使用的插件和桌面源文件，不切换工作区分支。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/worker-versions.mjs
```

分别编译旧版和当前的 `OperationsWorker`，连到[独立的 FastAPI 测试进程](worker_peer.py)，运行旧旧、旧新、新旧、新新四种组合。每组都有独立的临时目录和离线浏览器上下文。测试宿主提供本地请求桥、界面控件占位及嵌入页接口，实际挂载执行组件，运行轮询时钟、登录识别、内容采集和回执。网页只返回合成的登录和搜索结果，不连接真实平台。

四组均应只领取一次账号检查、一次采集，回执归属原业务、主题和执行窗口。只有新新组合协商读取协议 2 和写入协议 1，采集回执须携带同一终端、代次和尝试。旧执行端连接新后端时，新版专属的作品计数留在队列中。新执行端连接旧后端时，无法识别的任务在网页步骤前被拒绝，后面的旧任务仍能完成。以上四组均检查零提交许可请求、零外部动作和零额度扣次。

另跑一组当前执行端和当前后端的 `busy-recovery`。测试进程先对共享目录持有写锁，再单独锁住另一个主题。首轮应返回 503，桌面出现繁忙提示。次轮可用主题领取账号检查，繁忙主题单列。解锁后采集正常完成，核对两个主题均恢复、临时错误已消失、两条命令各领取一次且各有一条回执。

`late-lock` 场景在账号检查与采集分别领取提交后，立即由另一 SQLite 连接独占共享目录，直到私有接口返回。两条命令都应在原窗口各收到一次并分别回执。若提交后仍需另开连接读取账号状态，测试会因目录被锁而失败。

另有两组使用 v0.3.0 的桌面组件连接当前后端，处理一次已批准的合成回复。正常流程只有一次许可和一次本地页面点击。另一组在最后一次申请时人工接管再交还，要求申请被拒、页面无发送、原通知仍待核验。两组再次运行计划都不得重复派发。这里使用隔离的浏览器页面与模拟的宿主桥，未验证跨版本真实平台写入。

新版桌面连接旧版后端时还会登记一个含合成临时令牌的测试入口。先断言旧版确实返回了测试值，再检查桌面目录只保留首页和待确认标记、界面无原始值、没有打开该网站的嵌入页或发起请求。请勿在演练中使用真实链接和凭据。

## 补全来源后更新引用

在仓库根目录激活项目环境，准备测试环境、Chrome 与一次桌面构建，运行

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/source-refresh.mjs
```

演练使用临时业务库、Starlette 测试客户端和桌面实际对话框、按钮及复选框。宿主请求通过测试桥接，文案和两条长资料使用本地样本。分别在 390 和 1100 像素窗口核对正文差异、展开全文、按 Escape 取消与逐条确认。结束时验证只增加一份历史修订，没有自动排期、发布命令或提交许可。

## 引用历史跨版本回退

激活项目环境并准备测试环境后，从仓库根目录运行

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/citation-rollback.py
```

脚本从本地 Git 归档取出 `01ae8f3316` 的运营插件，在临时目录分别运行原业务、新旧客户端。旧版必须能恢复普通备份且拒绝含引用历史的备份，新版恢复后需保留旧正文和核对入口。无需切换工作分支，不连接真实平台。

## 经营判断撤回与早期版本回读

在已激活的仓库根目录运行。本地需有 v0.3.0 的 `1992246c0c`。五个隔离进程依次创建连续两周的判断、用旧版读取、新版撤回、旧版重新读取和新版核对。演练对比传给旧版模型入口的实际数据，确认没有重新启用更早的建议。升级后复查首次回执和八条引用，检查原任务未变，无网页动作或写许可。模型传输为本地测试实现。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/weekly_decisions_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_weekly_decisions.py
```

## 发布周历史与跨周采样

在已激活的仓库根目录运行。本地提交 `6aed044d8b` 与当前插件在五个隔离进程中交替打开同一份临时业务库。先用旧版建立上周日的合成发布记录，并分别给上周和本周设置不同指标。升级后核对原口径，回退补录零值，再升级及重启后核对原作。全程检查无新网页命令、写许可及执行任务。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/measurement_history_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_measurement_history.py
```

## 采样明细和冲突补录

在已激活的仓库根目录准备测试环境及本地提交 `860ae6340a`，运行

```sh
scripts/run_tests.sh tests/plugins/test_operations_measurement_evidence.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/measurement_evidence_rollback.py
```

[六进程演练](measurement_evidence_rollback.py)在旧插件中建立上周发布记录和两个采样时刻相同、时区写法不同的冲突读数。升级后查看明细并预览一次较晚的实际采样。切回旧插件再导入一条同刻读数，升级时原确认应失效。刷新、重新预览并保存，丢弃响应。降级时旧版应采用较新的读数。重启后只读核对原请求，并从原发布记录与周复盘查看原始冲突和新值。另在临时目录恢复业务备份，检查保留四条观测且没有新增发布许可。

## 按发布周批量登记读数

在已激活的仓库根目录，准备项目测试环境和本地提交 `203db671c0` 后执行

```sh
scripts/run_tests.sh tests/plugins/test_operations_measurement_batch.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/measurement_batch_rollback.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/measurement_batch_pair.py
```

[跨版本演练](measurement_batch_rollback.py)用六个隔离进程打开临时业务库。旧插件建立上周的两篇发布记录，新插件预览一批补录。旧插件先登记一篇的零值，再升级时旧预览必须失效。重新预览只新增另一篇，故意丢弃响应。降级后逐篇核对，再升级检查整批、原周口径、本周目标和业务备份恢复。迁移不能带入写许可或复用原确认。

[批量对照](measurement_batch_pair.py)用同一份临时业务数据分别运行旧版逐篇登记和新版批量预览、保存。两组都包括前后各一次工作计划查询，逐篇路径对每篇调用一次查询和一次保存。比较指标编号、存储内容、复盘结果和未处理更正。输出的请求数只统计调用的后台接口次数，SQLite 执行步数只统计主题库连接上的操作。没有网页访问、模型调用或真实发布。

## 本周指标与旧版补录

在已激活的仓库根目录运行。六个进程按顺序切换本地提交 `4dcff3d930` 和当前插件，始终使用隔离业务库。旧版建立合成发布记录和 24 小时零值，新版配置 48 小时口径后，必须提示待登记。回退补录、再升级核对，应准确识别原作和读数并刷新计划。停用后再次回退、升级，原指标保留且不重复开启提醒。不会访问真实平台或付费模型。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/weekly_measurements_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_weekly_measurements.py
```

## 发布记录补录与断线核对

在已激活的仓库根目录运行。五个隔离进程在本地提交 `95c2afd1c4` 与当前插件间切换。旧版建立带许可和合成回执的原作，新版补录后丢弃响应。旧版需同时读到 24 小时的零值和 48 小时的登记值。再升级后按原请求查回结果，重复提交不新增读数。没有新网页命令、写入许可或原帖采样。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/publication_measurements_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_publication_measurements.py
```

## 从候选选题进入训练室

### 改稿与采用记录

使用项目测试环境和本地提交 `c93d68a658`。[六进程演练](writing_outcomes_rollback.py)用旧版生成三篇合成稿件并分别改题。升级后暂停一条样本，回退时拒绝不支持的操作，再升级确认暂停仍生效。恢复参考后明确采纳建议，用旧版恢复历史偏好，最后核对同一组依据不会再次生成相同建议。全程不产生排期或外部操作。

```sh
scripts/run_tests.sh tests/plugins/test_operations_writing_outcomes.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/writing_outcomes_rollback.py
```

### 暂不发与恢复

使用项目测试环境和本地提交 `3c58ff517b`。[六进程演练](creative_decision_rollback.py)从旧版待审稿开始，新版确认暂不发，旧版核对不能列出、审核或分发，再升级恢复。旧版和新版回读正文、图片、创作卡及人工审核状态。重复请求不能恢复旧许可或新增外部动作。

```sh
scripts/run_tests.sh tests/plugins/test_operations_creative_decisions.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_decision_rollback.py
```

### 训练室多图送审

使用项目测试环境和本地提交 `49d827c8e6`。[六进程演练](training_images_rollback.py)用临时业务交替读取训练簿。旧版创建带实拍的练习，新版选择三张合成图并调序，旧版须拒绝新请求且不生成单图稿。升级后送审，旧版核对原卡和图片顺序，再升级重放只得到同一份待审稿。全程不得新增排期、外部命令、发布动作或许可。

```sh
scripts/run_tests.sh tests/plugins/test_operations_training_images.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/training_images_rollback.py
```

### 公开标题与局部修改

使用项目测试环境和本地提交 `aab061ae01`。[四进程演练](creative_preview_rollback.py)用旧插件产生待审稿，新版只修改公开标题，回退后旧版能读到公开标题但拒绝新的编辑请求。再升级后从修改记录撤回，核对正文、图片、引用、原卡和历史。全程使用临时业务、合成图片与本地响应，禁止产生发布动作或许可。

```sh
scripts/run_tests.sh tests/plugins/test_operations_creative_preview.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_preview_rollback.py
```

### 分享判断与手动恢复

使用项目测试环境和本地提交 `638a731a44`。[六进程演练](topic_value_rollback.py)先生成旧版候选，升级后核对未判断的卡片只供人工选择。回退旧版检查不能自动选用高分存疑或跳过的题目。再次升级恢复指定题目，新旧插件分别确认用户选择未变，未新增稿件、排期或写入许可。

```sh
scripts/run_tests.sh tests/plugins/test_operations_topic_value.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/topic_value_rollback.py
```

### 正式写稿中断与回退

使用项目测试环境和本地提交 `977520ee6a`。以下[六进程演练](creative_recovery_rollback.py)只用同一临时业务、离线响应和合成实拍。新版保存带图文分工的提纲后中断。旧版的写稿要求不同，模拟在请求提纲时中断，确认未复用或改动新版提纲。回到新版继续成稿，审核中断后仅补审核。旧版手改后，新版拒绝过期审核结果，保留一个提纲和一篇稿，没有产生排期。

```sh
scripts/run_tests.sh tests/plugins/test_operations_creative_recovery.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_recovery_rollback.py
```

### 创作卡及普通候选试写

创作卡演练需要本地提交 `f0913d7538` 和项目测试环境。用临时业务和合成实拍核对试写、旧版拒绝送审并另存普通练习、升级恢复、待审核稿回读、重复送审及迁移隔离。

```sh
scripts/run_tests.sh tests/plugins/test_operations_creative_training.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_training_rollback.py
```

从已激活的仓库根目录运行，需项目测试环境和本地提交 `52f59fa6d4`。

```sh
scripts/run_tests.sh tests/plugins/test_operations_topic_training.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/topic_training_rollback.py
```

[交替演练](topic_training_rollback.py)用六个离线进程共用临时业务。旧插件通过本地模型传输生成有原文引用和作品反馈的候选，保留已指定的题目。升级预览后降级，旧插件拒绝新选材和试写请求。再次升级后只生成一次训练稿。旧插件复查原回执并撤回选题反馈。新插件拒绝过期候选的新试写，原练习和指定题目仍保留。备份恢复不得带入练习正文或临时凭据，网页命令和提交许可不得增加。

## 发布反馈和选题撤回

在已激活的仓库根目录运行。使用本地提交 `a8bc12123b` 和当前插件，五个离线进程共用隔离业务库。旧版建立合成发布记录和零值读数，新版保存反馈、生成候选、验证复用并选定题目。另一个进程撤回反馈后，旧版及再升级的新版都应保留已指定题目，不能继续自动选用原候选。全程仅有最初的合成发布动作和一份本地许可，不访问真实平台或付费模型。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/topic_feedback_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_topic_feedback.py
```

## 网页草稿跨日核对

在已激活的仓库根目录准备测试环境、桌面依赖、本机 Chrome 和本地提交 `8414c5192b`。

```sh
scripts/run_tests.sh tests/plugins/test_operations_web_draft_reviews.py tests/plugins/test_operations_carryover_drafts.py
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --library --lookup --drift=reset
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --training --library --linked --drift=account
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --library --plaintext --drift=replace
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --library
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/draft_review_rollback.py
```

前三组离线浏览器演练只向临时合成页填写一次，分别让网页在读回前重置正文、换号、替换控件。删除版式后从普通页面管理原填写记录，核对取消、确认和撤销，期间不再填写、提交或导航。第四组是读回成功的对照。

跨版脚本用旧插件建立未读回的合成尝试，将临时记录移至往日。升级后登记人工核对，降级验证旧版仍保留原结果、不能使用新版凭据。重新升级后导出业务并恢复到另一临时目录，确认防重保留、人工结论不导入。原业务撤销核对并重启，再次查询跨日清单，没有额外填写或发布。 最后在同一业务下新增共用账号的第二个主题，验证原尝试不会归入其他主题。从第二个主题切换站内账号后原清单隐藏该记录，恢复原账号后只在原主题可见。

## 跨日提醒与旧版人工核对

通知的跨版本演练独立运行。在激活仓库根目录执行下列命令，用本地提交 `a4588100a4` 和当前插件轮流打开同一份隔离业务库。核对未签收的纯通知提醒不交给旧窗口，新窗口重领保持原编号，签收重启后不重复。次日再提醒，回退旧版办结后不再重领。全程检查没有模型请求、写许可和外发动作。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/carryover_inbox_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_carryover_inbox.py
```

第二条命令同时对照一条未决通知在加入历史记录前后的查询开销。测试记录 SQLite 虚拟机执行步数，不把步数当作耗时或模型费用。

在已激活的仓库根目录运行下列命令。脚本从本地 Git 读取 `8568cb0c3e`，使用独立目录和八个离线子进程轮换新旧插件。依次核对旧库升级、未签收断线、旧版办结一条、重领剩余条目、签收后重启、次日重查以及旧版全部办结后不再提醒。全程检查没有外发命令或写许可。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/carryover_rollback.py
```

## 本站答复的请求对照与回退

在已激活仓库根目录运行。使用本地 Git 提交 `076fbe038a` 和当前插件，在隔离目录通过本地模型传输处理同一组评论。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_answers_pair.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_answers_rollback.py
```

第一组使用同一份旧库快照，逐条拟稿或选用已明确保存的完全相同问题的答复，复核后检查复制结果、请求次数和预算台账。六条评论中有两个重复问题，另有只差标点的近似问题。仅统计这组固定输入的请求变化，不能推算真实费用和质量。

第二组交替打开六个进程，验证旧版收件与拟稿、新版记住答复、旧版拒绝复用请求并办结原评论、新版复用、旧版删除网站和新版复查清理。两组都检查未产生外发命令、动作或许可。

## 自定义网站评论拟稿的跨版回退

执行下列命令，在六个隔离进程中交替运行本地 Git 提交 `546bb2c9f1` 和当前源码。旧版教学并接收一条评论，新版通过本地测试传输调用一次无工具的运营会话，保存人工复核后的改文。回退后旧版接手，再升级时只接受当前修订的复制请求。旧版办结后再次升级，检查消息已关闭，未出现第二次模型调用、外发命令、写许可或发布动作。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_reply_rollback.py
```

## 只读比对本人回复

在项目测试环境运行。四组演练先经过原评论定位和测试剪贴板，再登记手动尝试，由合成网页独立呈现本人回复。分别测试错误署名、原文核对、逐步授权和核对后保留待处理状态，检查没有额外复制、平台提交或模型调用。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --check-reply
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --check-reply --heading
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --check-reply --channels
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --check-reply --channels --heading
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_reply_evidence_rollback.py
```

最后一条命令用本地提交 `c11a05f12e` 和当前插件轮流打开隔离库。旧版登记后，新版核对网页并保留原尝试。回退旧版不能按未发出重新办理。再升级后人工确认，重启复查网页依据与处理结论均保留。

## 手动回复登记与回退

在已激活的仓库根目录执行。脚本交替使用本地提交 `088263a38c` 和当前插件，旧版收件并保存手写稿，新版登记手动尝试，旧版尝试沿用旧凭据。核对为未发出后仍需重新复核。再次登记并选择停止处理后保留两次结论，检查没有网站动作、写许可和模型请求。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_reply_checks_rollback.py
```

## 从已复核回复定位原评论

在项目测试环境中执行下列命令。每次演练只访问拦截后的合成站点，临时业务库中生成一份手写并复核的草稿，复制结果由测试面板接收，系统剪贴板保持不变。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --origin
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --origin --heading
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --origin --channels
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --origin --channels --heading
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/notification_origin_rollback.py
```

前四组在原收件后把另一条改成相同文字，调换列表顺序。检查遮挡时零正文读取、原编号独立描边、改文后边框消失、文字不符时不复制和恢复原文后再次核对。脚本核实网页没有收到后台凭据或回复文本。最后一组使用本地提交 `12ee023c27` 与当前插件交替处理同一份记录，验证旧收件不会被新规则重新归属、旧版可以本地查看草稿，接手和办结会使旧引用失效。

## 从普通页面回退草稿与评论版式

准备项目测试环境、桌面依赖、本机 Chrome 和本地提交 `30b0e90e2a`。在已激活的仓库根目录运行

```sh
scripts/run_tests.sh tests/plugins/test_operations_web_lesson_versions.py
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --versions
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --channels --versions
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/lesson_versions_rollback.py
```

两组 Chrome 演练使用拦截网络的合成站点。示范第二种版式后移除原编辑页或列表，从普通页选回第一版，检查新版本的验证进度为 0/2。草稿回到两个新页面验证后不重复填写。评论规则回退不增加正文读取或收件。最后一组用新旧插件交替打开同一临时业务目录，检查未保存版本号的历史、待验证状态、重新验证和旧版删除后的清理。

## 手动网站评论通知教学

准备项目测试环境、桌面依赖和本机 Chrome，在已激活的仓库根目录运行

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --heading
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --channels
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/notification-lesson.mjs --channels --heading
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/notification_rollback.py
```

浏览器脚本分别使用列表标签和关联标题。脚本拦截网络，用合成网页、实际桌面组件及独立的临时业务目录检查未勾选时零正文读取、预览取消、改文拦截、换页清空、手工接收、重复跳过、冻结和恢复。加 `--channels` 验证三栏选择、遮挡、改选和未选区域零正文读取。断言没有命令、写许可、模型费用事件或额外网页请求。

评论和草稿演练都会在确认前模拟页面隐藏，断言原文消失且未收件、未填写。评论演练在首次接收入库后丢弃响应，必须只查询一次本地计数，不携带评论。再次手工批准相同列表应全部跳过。跨版本演练核对回退再升级后的原批次计数，旧版重新教学后该批确认失效。

每组还会移除演示页上的原列表，检查存在敏感字段时停止，取消操作和换账号时不变更规则，确认停用和删除后保留已接收的消息。

回退脚本从本地 Git 归档提取 `49ee0e444b` 的插件。新旧解释器分八步交替读写同一临时业务库，检查双向冻结、历史预览拒绝、独立进度、旧版移除网站和接收记录保留。子进程禁用网络。

## 查找较早的普通草稿

在已激活的仓库根目录准备项目测试环境、桌面依赖、本机 Chrome 和本地提交 `c5d1975f60`。

```sh
scripts/run_tests.sh tests/plugins/test_operations_web_draft_lookup.py
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --lookup
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --lookup --plaintext --learn-path
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --lookup --linked --drift=reset
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --lookup --library --linked --drift=account
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/draft_lookup_rollback.py
```

浏览器演练在同一临时主题中追加十篇标题命中的新稿、一篇私有稿和一篇只在正文命中的稿件。检查原稿已离开最近列表，正反翻页均能在第二页定位它。查找和预览阶段不向网页传递查询词、未选稿件或正文。用户确认后只填写一次，重绘丢失文字时保留未确认状态。查找与训练室候选分开演练。

跨版本演练使用六个独立进程。旧插件不能使用新版选稿凭据，授予一次填写后中断，再降级创建同文副本。重新升级后两份稿件都保留未确认状态，不能重复填写。再用业务导出文件恢复到临时目录。检查没有迁移教学、预览及账号租约，恢复后按原站点和账号查询时两份稿件仍不能重填，另一个站点不沿用该状态。未访问真实网站。

## 手动网站空白草稿教学

激活项目环境并准备测试环境和 Chrome 后，从仓库根目录运行

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --plaintext
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --learn-path
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --learn-path --plaintext
```

使用临时业务库和拦截的 `draft.invalid` 合成网页，加载压缩后的桌面教学组件和真实路由。登录观察、宿主按钮及接管由夹具提供。检查页面改变后旧确认失效、验证次数、冻结和回退，验证预览取消、账号改变和超限均不填写。仅在明确确认后传送一次合成样稿，检查表单实际文本和新页面防重，并要求提交、模型调用与额外网络请求均为零。

每种组合先在测试首页查找两个站内入口，排除私信和站外链接。链接改变时拒绝旧选择，重新查找后核对描边效果且网址不变。用测试窗口主动打开编辑页，完成验证后再回首页，只有匹配的入口显示已验证。 每次验证后重读训练目标，检查两份独立样本完成前不给出长度限制，完成后按用途和编辑区类型提供一致的长度提示。

加 `--training` 时不准备正式稿件，只在私有训练室录入合成样稿。使用另一个测试面板主动选择来源，确认后撤回，再重新选择。相比普通草稿流程，还要核对选择前和撤回后的空列表、再次选择后的版次，以及读回结果和署名冲突在训练室的归属。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --training
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --training --learn-path --plaintext
```

`--plaintext` 使用多行纯文本编辑区，要求网页在确认前改成富文本时中止。核对填写后只有一个文字节点，按原文保留换行。 `--learn-path` 改用 `/studio/story-pad`，核对页面标题从写文章变成新建帖子时停止，私有教学接口不接收原始路径或标题。

在同一命令中追加 `--drift=reset`、`--drift=replace`、`--drift=account` 或 `--drift=captcha`，分别在填写后模拟网站重置正文、替换编辑控件、切换账号和显示验证码。每次只选一种。脚本要求原稿只传送一次、没有成功回执，重开编辑页仍提示结果未确认并阻止重复填写。可与 `--plaintext`、`--learn-path` 和 `--training` 组合使用。

`--semantic` 在测试页面改用自定义字段名和匹配的无障碍标签。演练检查原名未离开网页、验证后改名时提示冻结、确认后只填写一次。可与训练、路径、纯文本和页面变化选项组合。

`--linked` 将标题通过 `label for` 关联，把正文框直接放在另一个标签内。在验证后更名、隐藏标签，确认旧版式不能继续使用。加入 `--drift=caption` 可验证填写后更改可见标签时保留未确认记录。可用 `--linked --learn-path --training` 检查训练来源和账号隔离。

加 `--library` 可验证原编辑页不可用时的[草稿规则管理](draft-library.mjs)。脚本在填写和防重复核后移除写作入口，先在敏感页面尝试查看，再到普通页面取消停用、换账号、停用和删除。模拟删除已提交但响应丢失，核对重读后的状态及原稿核对记录。删除规则后和独立核对公开页面后，分别查看历史记录、筛选未确认和切回全部。要求记录不包含原文、身份和尝试编号，且公开署名差异不改变填写状态。可以组合 `--linked --learn-path --training --drift=caption`。

每组都会在正式示范前依次标出标题框和正文框，检查切换标记、光标、网址、滚动位置、原生取值和输入事件。随后用遮挡层阻止标记，确认失效后重新识别。对新字段名，还要在改名后核对变化提示并再次标出标题框，期间不能增加验证次数。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --semantic --training --learn-path --plaintext
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/draft_fields_rollback.py
```

第二条命令在临时主题内交替运行 Git 归档 `2493d97ff9` 和当前源插件，检查旧预览、标签示范、旧版拒收、消费许可后中断、回退重验、独立停用和删除、旧版重学及再次升级后的防重状态。使用合成稿件，未向网页交付。

同一次演练在释放接管后调用 [draft-observation.mjs](draft-observation.mjs)。先验证搜索和公开正文，再手动选择合成文章，依次检查填写同文、署名变化与登录切换。详情页核对期间不得访问其他页面。公开文章由独立夹具提供，未操作发布。

## 手动打开本人公开作品后核对

在激活的仓库根目录执行。Chrome 只访问受拦截的示例网页。每组先完成原有搜索、正文、草稿教学和填写，随后手动打开从未列入搜索结果的两个合成作品，核对确认前不取正文、取消、署名改变、同文多地址和历史展示。再次打开最初搜索到的地址，修改公开正文并主动比对两次。此时应有四条差异，包括一次署名变化、两个新增地址和一次改文。检查登记、取消和撤销时不再读正文、填写、提交或请求模型。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --public
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --public --learn-path --linked --library --drift=reset
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/draft-lesson.mjs --public --learn-path --semantic --plaintext --training
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/draft_public_rollback.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/draft_evidence_rollback.py
scripts/run_tests.sh tests/plugins/test_operations_web_draft_evidence.py
```

`draft_public_rollback.py`在临时目录里用本地 Git 提交 `a9e9236af8` 和当前插件交替处理同一笔填写。回退后旧版可以查看证据，不能使用新许可。重新接管并升级后旧确认不能继续，填写防重保留。

`draft_evidence_rollback.py` 使用本地提交 `a18124f483` 和开发版的实际运营插件。在隔离临时目录中依次建立旧摘要、升级、降级比对、再升级和重启。确认旧版反复检查同一处改文没有重复增加差异，先前的核对结论仍可查看，变化前的确认不能重放。备份恢复后检查站内证据未导入且防重保留。最后清除脚本创建的临时主题，验证原站内证据清理。

## 目录刷新与添加平台回执

在仓库根目录用 Node 22、项目测试 Python 和本机 Chrome 运行[添加演练](platform-recovery.mjs)。

```sh
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_platforms/platform-recovery.mjs
```

脚本加载开发中的添加表单、平台列表和目录状态，使用临时业务、实际工作区接口和 SQLite。窗口控件、图标及传输层由本地演练提供，拦截网页请求。两次添加前分别扣住一份旧目录。第一次须在旧目录返回前显示已保存的入口。第二次在提交成功后丢弃响应，再点击「核对是否已添加」。最后放回旧目录，检查两次添加各提交一次，窗口和数据库都保留两个新入口，没有打开网页。

## 在 Mac 安装包内完成网站教学

在[分时搜索预览包](../../docs/architecture/05-acceptance.md#v040-分时搜索与手机试稿迁移)中，`NEW_APP` 指向已验签的新版应用，`OLD_APP` 指向 v0.3.0 原版。保持演练窗口在前台，等待两个相邻的整分钟。此演练独立运行，不与手机、试稿或规则回退合用。

```sh
BUILD=13b077351c94604c590e6269f52b393208c4fe1c
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')" \
  --collection-articles --reading --legacy-app "$OLD_APP"
```

两次预约访问相同搜索地址，第二次只展示另一篇文章。核对两次请求的时间和顺序，确认打开待读网址前没有访问第一篇。丢弃首份预览，重新预览并确认入库。用新旧后台读取同一条资料，并在新版复核两次预约记录、一次正文保存、一次资料扣费和零写入许可。

[栏目教学本地预览包](../../docs/architecture/05-acceptance.md#v040-栏目教学与手机文章预览)支持从相对路径识别搜索入口。在已验签的新旧 ZIP 解压应用之间进行以下演练。将 `NEW_APP` 指向当前包，`OLD_APP` 指向原始提交 `1992246c0c` 构建的 v0.3.0 应用。使用 Node 22 和项目测试 Python。

```sh
BUILD=3e7c0b0f8e7a8843771e1d965288fc9059a08d88
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')" \
  --collection-articles --loading --trial --drift --legacy-app "$OLD_APP"
```

首次探索必须等取消回执并重新核对当前窗口，选择「帖子」前不能出现确认步骤。试跑包含重复、空结果和加载超时。调换栏目次序后只应取到四个帖子。确认原文后换版、回退，旧步骤应以零次试跑恢复。可选的 `--legacy-app` 用旧版包内运行时只读核对同一份正文的地址、编号和内容，再由新版复查。另见[从包内重启接收手机文章](android-lab/README.md#用打包版桌面核对手机文章)。

对[手机交接与网页复核预览包](../../docs/architecture/05-acceptance.md#v040-手机交接与网页复核预览)，还可叠加试运营登记、署名和日期核对。将 `NEW_APP` 指向已在本机验签的 ZIP 解压应用。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from c434aef98d4133d78c41224ec47c1657a7671686 \
  --desktop-node "$(node -p 'process.execPath')" --loading --drift --trial
```

驱动为模拟站点登记一份试稿、一条收藏读数和周判断。在同一详情页先改变署名和日期，再仅核对文字，最后恢复匹配的作者标识与时间。每次检查实际读数的可见性。退出后独立核对最新比对记录、已恢复读数和停用的旧建议。另见[包内 Android 交接](android-lab/README.md#在-mac-测试包中交接人工试稿)。

对 [v0.4.0 预览包](../../docs/architecture/05-acceptance.md#v040-本地预览)，将 `NEW_APP` 指向已验签的解压应用。以下命令在独立配置内同时验证加载状态和版式回退。

```sh
BUILD=9e50be89fe82eb9c7ee81cf4ce492b90f0d818c2
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')" --loading --drift
```

启用 `--loading` 后，在首个有效样本与第二个之间多试一次持续加载的结果。页面仍含看似不同的链接，要求保留一次成功。下一次用上个关键词的旧结果占位，测试驱动只读核对临时业务库的加载检查，再在合成页面延迟 300 毫秒替换链接。新结果才能完成验证。全程五次试跑，历史记录显示两次成功。与 `--drift` 组合时共有 17 次访问。更早的包使用下面的普通流程。

需要 Apple Silicon、带 `node:sqlite` 的 Node 22、工作区 Playwright 和本地轻量包。实测使用 Node 22.23.2。将 `NEW_APP` 指向[对应的解压应用](../../docs/architecture/05-acceptance.md#首次连接与包内网页教学)。在仓库根目录执行。

```sh
BUILD=62a9439f58149e36be16be2ab40c9036b4901db3
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')"
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from "$BUILD" --desktop-node "$(node -p 'process.execPath')" --drift
```

[驱动](package_website.py)用包内运行时创建临时主题并开启资料采集，复用窗口测试的隔离用户目录、仅放行本地连接的代理和网关启停流程。[窗口操作](package-website.mjs)只在临时应用新建的运营网页分区提供 `classroom.invalid` 的固定页面。添加平台、学习搜索、确认规则、四次试跑和入库都通过真实桌面控件操作。文章链接由演练程序在合成网页上模拟用户选择。没有连接第三方平台。

首次「学习搜索」只点一次，等待连接由产品处理。广告变化、明确空结果分别不能完成第二次试跑。核对四条公开结果，分别打开示范文章、两篇试跑文章和待收录文章。丢弃一次预览后重新预览并确认。检查 14 次访问的完整顺序。退出后独立进程检查规则、反馈、唯一来源、一次扣次和零写入许可。旧包 `13a94da0bf` 在首次心跳到达前可能出现窗口尚未就绪提示。

夹具在首轮教学开始时不等待登录观察。单次搜索前会只读检查临时目录中的首次登录观察是否已完成，以免无关的首次账号变化在文章教学期间撤销旧许可。不会写入或伪造登录状态。若搜索后登录状态发生变化，需要重新搜索。

第二条以独立配置重复以上流程，再将搜索列表改为文章卡片。界面应冻结旧规则，允许重新示范并回退。独立检查进程核对历史统计、回退来源以及原文和扣次。共 16 次访问，没有为了回退再访问网站。

## 手机原图传输记录迁移

在 Apple Silicon 上使用 Node 22.23.2、Playwright 和两个已核对的解压轻量包。`OLD_COPY_APP` 对应 `62a9439f58`，`NEW_APP` 对应[新版 `67c05c64ce`](../../docs/architecture/05-acceptance.md#手机存卡复核和传输恢复)。在仓库根目录运行。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_transfer.py \
  --app "$NEW_APP" --built-from 67c05c64ce1903da8740fe08f10e75d8352032a9 \
  --legacy-app "$OLD_COPY_APP" --desktop-node "$(node -p 'process.execPath')" --simulate-focus
```

[传输演练](package_transfer.py)在临时用户目录放置[模拟设备程序](package-transfer-device.cjs)。它只识别测试设备、应用、图片写入和只读检查，校验收到的图片摘要，不执行传入的命令，不连接系统 ADB。窗口调用真实手机面板、主进程、包内素材服务及本机登记文件。系统确认回复由夹具提供。`--simulate-focus` 只在本次隔离窗口模拟焦点，省略时要求测试窗口有真实焦点。

四次启动依次验证旧版丢失回执、新版保留三类待核对结果、旧版读取新格式并确认原文件、新版复核同一副本。每次退出后，检查写入和核对次数、目录编号及登记文件。原始设备序列号不得出现在登记文件，核对成功后不应残留待核对的图片摘要。真实文件操作另见[本机与模拟器换线演练](android-lab/README.md#原写入尚未结束时换线)。

## 手机评论线索的编号迁移

原版 v0.3.0 尚不支持手机评论。要验证已有线索的迁移，请另用[评论编号演练](comment-upgrade.py)，从仓库根目录执行。需要本地 Git 历史中包含编号功能上线前的开发提交 `4a1e0842b8`。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/comment-upgrade.py
```

四个隔离进程先后使用旧插件、当前插件、旧插件和当前插件。旧插件登记两台设备摘要前八位相同的线索，另有一条已撤回和一条缺少评论编号。升级后核对编号和回执。再用旧插件撤回线索 3 并登记新评论，返回新版后新评论应取得线索 4，前两条线索和已撤回状态保持不变。检查外键、命令和动作表。双机回执见[模拟器演练](android-lab/README.md#评论和计数的登记响应中断)。

加 `--compare` 还会在升级后为缺少评论编号的第三条线索记录人工对照。旧版重开时仍须保持缺编号状态。由旧版撤回线索，再回到新版检查对照已清理。此参数要求新版包含人工对照功能。

也可使用两份轻量包的真实运行时。把 `PRIOR_APP` 指向已核对的 `9441363579` ZIP 解压副本，`NEW_APP` 指向 [`67c05c64ce` 解压副本](../../docs/architecture/05-acceptance.md#手机存卡复核和传输恢复)。需使用 Apple Silicon、Node 22 和工作区 Playwright。这里的旧包要能写入未编号的线索，原版 `1992246c0c` 不具备此功能。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/comment-upgrade.py \
  --legacy-app "$PRIOR_APP" --app "$NEW_APP" --built-from 67c05c64ce1903da8740fe08f10e75d8352032a9 \
  --desktop-node "$(node -p 'process.execPath')"
```

省略 `--desktop-node` 只测四进程回读。保留时还会启动一次新版窗口，在「用户互动 → 消息处理」打开原通知，核对两个手机来源。先取消撤回线索 1，再确认撤回线索 2。关闭应用后由独立进程检查线索 1、4 留存，2 已撤回。模拟数据只在临时目录内有效。

## 运营数据升级与旧版回读

从仓库根目录运行[升级演练](package_upgrade.py)。除最后一条外，以下命令使用本地测试环境。最后一条要求本机为 Apple Silicon，且传入当前提交构建的轻量测试应用。以下命令无需登录、安装到应用程序目录或启动 Gateway。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --comment-conflict
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --comment-conflict --due-publications
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --comment-conflict --due-publications --publication-samples
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --comment-conflict --due-publications --publication-samples --lesson-board
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --notification-handover
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --localized-articles
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --web-handover
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --shortcut-privacy
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --article-capacity
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --share-receipts
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --draft-sources
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --lesson-board --cancel-reservation
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --teaching-retention
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --region-articles
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --shortcut-privacy --region-articles --trial-feedback
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --app "apps/desktop/release/mac-arm64/营运智能体.app"
```

四次独立启动[检查进程](upgrade_probe.py)。先从本地 Git 归档载入 v0.3.0 的运营插件，准备一个已领取、结果未知的合成评论。新插件打开后读取未决统计并保存一条带采样时间的手机指标。旧插件回读，再由新插件打开。每次核对主题和账号归属、运营规则、来源、未知结果、命令和扣费。跨端指标应保留，同一评论不能再次入队。每个进程只操作本轮临时目录，限制网络和子进程。

第二条命令另开一个隔离业务，用同一许可传回两个不同评论编号。回退后和重新升级后检查两个编号、结果未知、仅一次许可和扣次、无再次派发。返回新版时要求冲突只能人工核对。测试已包含冲突处理的应用包时也可给最后一条命令加上 `--comment-conflict`。

第三条命令还会用旧版写入一条已到期和一条未到期排期。新版确认前者离线未入队，再由旧版取消两条排期。重新升级后，原定日期有一条到期后取消，提前取消的排期不入统计，整个过程无发布动作和命令。仅在包含新排期统计的应用包上使用 `--due-publications`。

第四条命令增加[两端读数回读](upgrade_samples.py)。独立业务中，合成作品只领取一次发布许可，再由原帖入口申请网页采样，另存两条手机分享并撤回其中一条。使用旧版回读后返回新版，网页 27 条评论和手机分享 31 条均须保留，缺失收藏不会补零，撤回过的 99 条不会恢复。不应有新的发布命令和扣次。测试包含第 3 版收件支持的桌面包时，在第四条命令末尾加 `--app` 及解压后的绝对路径。留存包还需传入 `--built-from` 和构建提交的完整编号。

第五条命令增加[离线练习卡未决状态](upgrade_lesson.py)。同一教学站点下，两部合成设备各完成示范与独立试跑。第一部领取一次存卡许可，回执保存在单独的测试文件中。回退时卡片仍待核对。重新升级后拒绝其他设备代领、代核对和重复保存。只有原设备回执生效，回放两次仍只有一份许可和一份回执，释放原租约，不产生平台动作。这里验证插件持久化和回退，Android 应用的实际存卡及重启由[双机演练](android-lab/README.md#两部手机竞争同一张练习卡)另验。

第六条命令验证[手机交还后的旧版调度](upgrade_handover.py)。新插件建立已批准、核验未生效、已经排队三条通知，模拟接管并明确交还。切回 v0.3.0，旧调度器不得再次入队，旧核验不得开放重试。旧执行器仍可领取原队列中的命令，但必须在申请提交许可时被拒绝。重新升级后再核对三份审批、三条原命令和两笔原扣次。可与前面的开关和 `--app` 组合。此项不涵盖接管期间强行启动旧版本。

第七条在普通路径之外独立演练 `/zh-Hant/find` 与 `/zh-Hant/post/first`。要求旧插件回读仍保留完整网址，再次升级后搜索模板保留语言目录、来源只有一份、手机线索关联一次、没有新增扣次和执行命令。只对包含多语言正文教学的版本使用 `--localized-articles`。

第八条使用同一账号的两个主题，在另一个主题接管网页。空闲检查应发现待派发的通知，明确接管并交还后原审批与旧核验均失效。v0.3.0 调度器不能再次排队，旧执行端可读原命令但无法提交。只对已包含网页交还保护的版本使用 `--web-handover`。

第九条用旧插件添加两条合成的[历史平台入口](upgrade_shortcut.py)。新版应隐藏带临时令牌的链接，确认改用首页后，回退和再次升级都只能读到首页。独立检查进程逐项核对账号下存储的两个平台编号、名称与网址。使用 `--desktop-node` 时，修复只能通过窗口完成。窗口先取消，再确认改用首页，回退后检查普通网址仍保留参数和片段，再次升级后检查新增带凭据的链接无法提交。旧版没有隐藏功能，若准备回退，请先在新版确认处理敏感入口。

第十条在原文章上增加[容量和回执核对](article_capacity.py)。第 1 条已关联网页，另有 99 条待核对的合成分享。演练把其中 1 条设为过期。满额后拒收新事件，明确清理过期记录后同一新事件取得第 101 号。v0.3.0 插件回读期间核对记录数与清除字段，返回新版后核对原来的三份回执。仅用于含手机文章回执查询的新版，不能与下方较早的构建编号混用。

第十一条加入[手机评论回执](upgrade_inbox.py)及[手机计数回执](upgrade_samples.py)。旧插件的三个接口都应拒绝准备请求和回执查询。两台模拟手机各登记一次同一评论，其中一台撤回。网页原通知到达后，切回旧插件再返回新版，检查一条线索已关联、一条已撤回，没有新增动作或命令。计数检查包含 `--publication-samples` 场景，另在新版本分别查询已保存和已撤回的事件。该开关只适用于含这两类回执查询的新版。

第十二条用旧插件创建一份[含失效引用的工作草稿](upgrade_draft.py)，把两份来源中的一份移入回收站。升级后只移除失效引用并保存，回退和再次升级时逐项核对标题、原文、修订号、有效来源和回收站状态。没有创建正式稿件或排期。传入 `--desktop-node` 时从「内容作品 → 草稿」打开实际编辑器，独立进程只核对结果。此场景需要含「移除失效引用」功能的新版。

第十三条用两个独立主题库对照[发放许可前后中断](upgrade_lesson.py)。一个保留已授权未核对的原卡，另一个由原设备明确取消尚未取得许可的领取。切回 v0.3.0 后核对登记和许可数量，再次升级时确认旧编号已失效。重新确认后可以用新编号保存一次。仅在包含取消功能的开发版使用 `--cancel-reservation`，较早的本机测试包不支持此项。

第十四条验证[教学记录的回收和彻底删除](upgrade_teaching.py)。新版在独立临时主题中创建搜索、正文、手机分享及练习卡领取记录，移入回收站后核对教学数据仍在。旧版在回退时彻底删除该测试主题。立即检查，重开新版后再次检查。网页规则、手机关联和文章索引应当已被清理，重复分享和同卡重复保存仍受限制。仅在包含本次清理功能的新版上运行。

同一开关还在主配置中创建[第二个演练主题](upgrade_pending_topic.py)，通过现有手机教学接口预留一项未完成的试跑。该主题保留到旧版回读和再次升级。窗口模式通过「管理业务与主题」检查待核对提示，先取消一次，再移入回收站，按名称找到该主题并恢复。退出后检查恰好两次状态变化，主题已暂停，同一项试跑仍待核对。不会连接手机、实际试跑或创建发布授权。

第十五条 `--region-articles` 在独立业务中组合验证 `/ja/find` 的搜索结果区、`/ja/post/` 的分区正文和手机分享。返回新版后，另一个窗口需要读到两次验证记录、原搜索范围和正文协议 2。仅适用于支持这两种分区的开发版，`cfcb77a33f` 包不含此功能。

第十六条 `--trial-feedback` 在修复后的入口上增加一次空试跑和一次重复试跑。回退前后分别核对四次试跑的成功数和失败原因。每次失败后先处理取消回执，再重新取得窗口会话。窗口模式另检查「搜索技能」中显示的两类失败次数。验证 `9441363579` 时省略该选项，验证更早的 `cfcb77a33f` 时还要省略 `--region-articles`。

另一个临时主题运行[公开文章回读演练](upgrade_articles.py)。按权限协议完成两轮搜索试跑、单次搜索、正文示范与独立验证，先登记合成手机分享，再明确保存网页原文并重放同一分享事件。旧插件检查来源保留，返回新版后核对规则、网页观察、手机记录、单次扣费和零外部命令。此步骤用合成页面结构与回执，设备和 Chrome 路径由上面的联测覆盖。

应用模式核对包内架构、提交号、运行时路径和模块实际加载位置。默认要求包内提交号等于当前 HEAD。工作区更新后，要回测已留存的测试包，追加 `--built-from` 和预期构建提交的 40 位完整编号。脚本确认仓库里存在该提交，并与包内清单逐字核对。只对自行构建或已经核实来源的应用执行此检查。

### 待核对手机试稿迁移

已登记发布的手机试稿另有[三进程迁移演练](reported_handoff_move.py)。在仓库根目录运行以下命令。默认提取 `3e7c0b0f8e` 插件，追加 `--early` 使用 `c434aef98d`。两种模式均可追加 `--legacy-app "$OLD_APP"` 使用已核验、提交对应的 Mac 包内后台。

如需首尾两次都用本次预览包，追加 `--app "$NEW_APP" --built-from 13b077351c94604c590e6269f52b393208c4fe1c`。这里的 `OLD_APP` 分别指向上面对应提交的预览包，不能沿用网站教学中的 v0.3.0。每个进程检查实际加载的插件目录。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/reported_handoff_move.py
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/reported_handoff_move.py --early
```

先在新版用合成业务交接并登记发布，核对备份没有带走交接正文、手机请求、作品链接或账号。支持格式 5 的旧程序应恢复并再次导出，早期程序应拒绝导入且没有残留业务。回到新版检查只有一条已登记记录、零待核对和零写入许可，再次添加平台后无法重传同文稿件。

在仓库根目录运行[交接迁移演练](upgrade_handoffs.py)。默认使用旧版 Git 归档。加上 `--legacy-app "$OLD_APP"` 可切换至原版 Mac 应用内的后台，应用路径见下节。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --pending-handoff --trial-attribution --layout-holds
```

用合成试稿创建已交接但未登记结果的业务并恢复。旧版应拒绝读取迁移目录。新版重启后仍可核对，在业务暂停时确认已发布，再次重启并重新添加平台，同稿不得再次交接。检查无执行命令。演练使用隔离数据，不连接手机或真实平台。

### 试运营指标争议期间回退

在仓库根目录运行[归因回退演练](upgrade_attribution.py)。第一条用本地原版 Git 归档，第二条使用已核对签名、从原始提交 `1992246c0c` 构建的 Mac 应用包内后台。将 `OLD_APP` 设为解压得到的应用路径。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --trial-attribution
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --trial-attribution --legacy-app "$OLD_APP"
```

在隔离业务登记试运营样稿、收藏读数及引用它的周判断，随后通过课堂网站规则核对出正文差异。旧版另补录一条咨询读数。两次读数都不能用于旧版计划，旧策略和周建议不应生效。返回新版后分别在原业务及格式 4 备份恢复的临时业务重验。新业务从暂停、无网站技能的状态开始，重新教学才可核对。两处都应在文字一致后恢复两条读数，不重启旧建议或产生写许可。这里使用真实插件与合成回执，未启动外部平台、系统安装程序或发布任务。

### 页面暂停期间回退

使用测试解释器运行 [页面改版演练](upgrade_layout.py)。默认用本地 Git 中的原版插件。第二条可改用解压并核对签名后的 v0.3.0 本机测试包。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --layout-holds
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py --layout-holds \
  --legacy-app "$OLD_APP" --comment-conflict --due-publications --publication-samples \
  --lesson-board --cancel-reservation
```

每轮在临时配置的两个独立业务库分别制造图文发布、主动评论控件变化。新版保存暂停后，由旧版尝试领取已有的另一篇排队稿件，并在修改规则前后分别请求新任务。预期领取被数据库拒绝，原排队项没有留下半次领取。两类任务各两次预留均被拒绝，旧版只读账号检查成功。旧版修改规则会依照旧逻辑取消原排队任务。返回新版时核对原暂停仍在，手动确认后仅预留一个新目标，发布许可和评论许可均为零。

此处使用合成账号和本地回执，未启动网页窗口。真实旧版可能直接显示数据库错误。仅覆盖同一业务目录原地升级和回退，新建目录及可移植备份另行验证。

### 两个轻量包交替启动

单独指定 `--app` 时，四步共用新包提供的 Python 与共享运行时，仅切换运营插件。另给 `--legacy-app` 时，准备数据和回退读取两步均使用本机从原始提交 `1992246c0c` 构建的旧应用内的 Python、依赖、工具与源代码。升级和重新打开数据时切到新应用。程序先核对两个包的提交和路径，再由各进程检查实际导入的共享运行时和运营插件。

把各自的 ZIP 解压到不同的空目录，分别设置 `OLD_APP` 和 `NEW_APP` 指向两份「营运智能体.app」。两份包的版本号都可能是 0.3.0，请用提交号核对。以下例子针对多语言正文测试包。加上 `--restart-gateways` 会在每一步读取前运行[轻量包后台检查](../../scripts/bundles/mac_compact_smoke.py)。四次均使用同一个临时 Profile，先停止对应网关，启动并确认就绪，再停止，最后由该版本的独立进程回读数据库。运行结束删除临时业务数据。所有操作都在包外的临时配置中执行，不需要系统安装。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py \
  --legacy-app "$OLD_APP" --app "$NEW_APP" \
  --built-from a1f97b9bb3910ebd890c29c0227a9af07ab11497 \
  --comment-conflict --due-publications --publication-samples --lesson-board \
  --notification-handover --localized-articles --restart-gateways
```

检查输出中的 `runtime` 与 `legacy_runtime` 均为 `packaged`，`gateway_starts` 为 4。演练不启动 Electron 主窗口，不更改系统安装、登录项或用户现有配置。系统更新器、签名信任、真实密钥和登录状态需要单独验收。含迁移防重记录的新格式仍需下方的拒绝回退检查。

验证[网页接管保护测试包](../../docs/architecture/05-acceptance.md#共享账号接管保护与手机线索编号)时，将上方命令的 `NEW_APP` 指向对应版本，将构建提交替换为 `5696de0f486d7639fc71b92080fe292097bc4407`，加上 `--web-handover`。验证[历史入口修复包](../../docs/architecture/05-acceptance.md#历史平台入口修复与多语言隐私检查)时，使用 `7a2b79d384ca53942cfecd06bdf6659909d1b963`，再加上 `--shortcut-privacy`。旧版始终使用 `1992246c0c`。使用收件回执和草稿来源测试包 `a77f45345662663951c044a6e21e2506c6bca2e0` 时，省略下方命令中含 `--cancel-reservation` 和 `--teaching-retention` 的整行。

要验证完整应用，请在 Apple Silicon 图形会话中使用以下命令。需要 Node 22 和已安装的工作区 Playwright。只传入本机已核对的两份测试应用。[窗口检查](package-window.mjs)会短暂显示应用，在隔离的首次启动页面选择「稍后再选择提供方」，并通过侧栏打开工作计划。该模式自行管理网关，与 `--restart-gateways` 分开运行。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_upgrade.py \
  --legacy-app "$OLD_APP" --app "$NEW_APP" \
  --built-from 67c05c64ce1903da8740fe08f10e75d8352032a9 \
  --comment-conflict --due-publications --publication-samples --lesson-board \
  --notification-handover --localized-articles --web-handover --shortcut-privacy \
  --article-capacity --share-receipts --draft-sources \
  --cancel-reservation --teaching-retention --region-articles --trial-feedback \
  --desktop-node "$(node -p 'process.execPath')"
codesign --verify --deep --strict "$OLD_APP"
codesign --verify --deep --strict "$NEW_APP"
```

旧版先创建合成主题。之后每次切换都先启动目标包，退出窗口后再用同一版本的独立进程核对记录。渲染器和后台均在临时目录中使用独立用户数据，关闭系统协议注册，使用测试钥匙串和仅放行本地连接的代理设置。每次启动前和退出后均停止该临时配置的网关。演练检查可执行文件、用户目录、包内后台启动记录、原主题和实际加载后的计划内容。四轮通过时 `desktop_windows` 和 `gateway_starts` 均为 4。此项不验证覆盖安装、系统重启或登录凭据迁移。

同时选择 `--shortcut-privacy` 和 `--region-articles` 时，首次升级会用包内接口在修复后的入口上登记一组分区规则。回退原版再升级后，窗口进入「搜索技能」，核对日语搜索路径、结果范围和正文状态，停用该技能并重新打开目录。必须看到「恢复此技能」，正文随搜索暂停，独立进程核对原站点编号、停用状态与两次验证记录。未启动窗口时，程序只核对已保存的规则，不主动停用。

组合演练在初始窗口和首次升级窗口退出前观察账号占用表，持续 2.5 秒无有效占用才关闭。遇到占用时保持真实窗口运行，最多等待 65 秒。超时会停止演练，不改写租约。

## 跨站选题反馈的独立样本与撤回

在项目测试环境运行 `scripts/run_tests.sh tests/plugins/test_operations_site_feedback_basis.py`，再运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_feedback_rollback.py`。需有基线提交 `82de8c419a`。四个进程交替加载旧版和当前运营插件，使用同一临时业务、合成的抖音作品和 24 小时读数，禁止联网。

1. 基线按五份独立分发审批保存记录，其中两篇源自同一原稿。选择按点赞数比较。旧版的前三个读数为 0、80、50。
2. 新版保留用户选择，排除第二次出现的同稿修订，采用 0、50、4。中位数从 50 变为 4，原先的选题依据失效。检查模型输入只有本篇标题、平台类型和方向。
3. 旧版撤回用户选择。再次升级后须保持撤回，重新选择也不能复用旧的选题依据。
4. 撤回共享图片后核对失效。所有历史发布记录、最终提交许可和本地扣额数量保持不变。合成读数不能用于评估实际转化或本人采用率。

## 双站分发超时与接管回退

在项目测试环境运行 `scripts/run_tests.sh tests/plugins/test_operations_distribution_expiry.py`，再运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/distribution_expiry_rollback.py`。需要本地有基线提交 `1b27db4abc`。四个独立进程使用同一份临时业务，使用合成稿件、图片、账号和页面回执，禁止联网。

1. 基线分别批准抖音和 B 站的合成稿。第一个站点取得一次最终提交许可，记录结果未知。让另一个站点等待领取超时。
2. 新版只结束未领取的一条，接管网页并交还。
3. 回退插件，复现接管前的自动核对仍会入队。不要让旧版执行这条指令。
4. 新版在派发前拒绝旧核对。手动核对超时后，只发起新的只读请求。迟到回执不能覆盖新请求，最终核对保留经验证的公开计数。

每步检查两个站点共两条写入指令、两次本地扣额和一次最终提交许可。演练不连接真实账号，不代表真实平台兼容性。

## 网页回复跨天超时与并发恢复

在项目测试环境中运行 `scripts/run_tests.sh tests/plugins/test_operations_site_expiry.py`。覆盖未领取超时、已领取超时、发放许可前后、重新核对和双窗口竞争。只读取详情不会发起核对。

运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/site_expiry_rollback.py`，需保留本地基线提交 `f0e04b7aed`。四个独立进程在同一临时业务交替加载基线和工作树插件，不启动真实网页或模型。用合成的上一日额度记录和过期指令模拟跨天。

1. 旧版在两个主题分别批准一条合成回复，仅第一条领取并获得一次写入许可。两条均超过等待时限。
2. 新版将未领取的一条退回草稿，另一条只能核对。分别检查原指令状态。
3. 回退后仅领取只读任务，让这次读取也超时。
4. 新版再次核对。迟到的旧读取结果不能覆盖当前任务，新核对完成后才显示已确认。每步均检查两个主题的发送指令、许可和原日额度。

## 网页回复只读核对跨版本回读

准备两个支持网页回复协议的本地 Apple Silicon 轻量包。分别把 ZIP 解压到独立目录，用完整构建提交号核对版本。使用项目测试环境运行以下命令。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/local_site_readback.py \
  --app "$NEW_APP" --built-from "$BUILD" \
  --legacy-app "$OLD_APP" --legacy-from "$OLD_BUILD"
```

四个进程共享一份临时业务并禁止联网。旧包录入合成的抖音评论和本地草稿，复核并批准一次。只在隔离库取得一次许可并记录结果未知，随后领取只读任务，切换合成身份再切回。新版须拒绝过期核对结果。旧包回读时只领取新的核对任务。再次升级后重传旧回执，确认不能覆盖新任务，再将相同的新回执交付两次。全程须只有一条发送指令、一次许可和一次本地额度记录。未启动浏览器或访问平台，不证明真实页面兼容性。

## 本地写作记忆跨版本回读

使用两个已有写作训练室的 Mac 包，分别设置解压后的 `OLD_APP`、`NEW_APP` 和对应的完整提交号 `OLD_BUILD`、`BUILD`。在项目测试环境中运行。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/local_training_upgrade.py \
  --app "$NEW_APP" --built-from "$BUILD" \
  --legacy-app "$OLD_APP" --legacy-from "$OLD_BUILD"
```

旧包在临时配置中保存三条合成批改、手动要求和关联资料，关闭自动积累并将资料移入回收站。新版先核对候选和失效意见不进入试写，再打开自动积累，验证剩余两票仅形成候选。恢复原资料后，回退到旧包核对完整规则，再升级撤回批改。全程使用知乎、微博的平台标识核对隔离，不登录、不启动后台、不调用生成服务。检查实际构建出的写作输入，不能用作模型效果验收或本人评分。

加 `--ordinary-edits` 可切换为普通稿件的本地改稿演练。旧包写入三篇合成稿，缩短正文后把一篇改回原文。新版应撤下缩写建议，再次缩写后可核对三篇依据并暂停其中一篇。回退旧包只修改无关的手动口吻，再升级检查暂停记录、恢复参考、采纳及还原旧偏好。旧版不识别普通稿件的暂停标记，回退时不要用旧版获取推荐。演练不会登录或送审。

加 `--transfer` 可单独演练业务备份，与 `--ordinary-edits` 二选一。旧包创建合成训练记录，回收引用资料并备份。新版在同一临时业务重做备份，检查失效规则已经排除。分开还原旧包和新包的备份，再用旧包读取新版备份。在新版只启用一条，修改保留期，重新导入到另一临时目录，检查所有写法都停用、未核对项仍在、未产生任务和稿件。旧格式没有训练原文，不能反查旧备份中每条规则的证据。

单独加 `--references` 演练已选作品的范文与评分。旧包在隔离目录保存合成作品、范文标记与评分，再回收它引用的资料。新包必须暂停使用这些参考并保留记录。恢复资料后，旧包应能读取同一份评分并保存无关的写作要求。再次升级后回收资料、分别撤销范文和评分，再恢复资料，确认撤销仍然有效。回退时只在资料可用的阶段打开旧包，旧版不会因资料回收而暂停范文。

单独加 `--copies` 核对旧训练记录。旧包在临时业务中对同一正文使用三个标题、空白和 Unicode 写法，另选一篇独立范文。新版应保留三次批改，只给一票，第二个参考位置仍能选到另一篇。旧包回读时只改保留期，新包再核对撤销、独立支持和稳定写法退回候选。旧包对历史副本仍可能重复计票，不用旧版判断实际支持篇数。

## 本地工作草稿跨版本回读

在 Mac 上准备两份已核对来源、签名和提交的应用包。将 `OLD_APP`、`NEW_APP` 分别指向解压出的应用，将 `BUILD` 设为含草稿归属校验的新包完整提交号。旧版默认取原版 `1992246c0c`，其他版本额外传入 `--legacy-from` 和对应的完整提交号。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/local_workspace_upgrade.py \
  --app "$NEW_APP" --built-from "$BUILD" --legacy-app "$OLD_APP"
```

五个进程使用应用包内的解释器和运营插件，禁止联网，不启动桌面窗口、后台服务或网页。两个主题用相同草稿编号、标题和来源编号，分别保留不同正文与相反图序。新旧版各修改其中一份，重放保存请求不得新增修订。再升级后导出备份，在另一配置中先拒绝归属错位的测试包，再恢复原件，检查图片内容、排列、加粗标记、来源、版本、主题设置、停用状态和零外部动作。该场景不能代替平台授权、页面暂停或窗口升级验收。

新包包含中断恢复功能时，可加 `--interrupt-restore`。在新的临时配置中，额外启动的包内进程会在写入首张配图后以状态 73 退出。下一进程先检查业务不可见且文件已实际落盘，再验证错误备份被拒、原备份可恢复。每个主题只应保留一份登记的数据库，原来的编辑、引用、素材和权限断言仍需全部通过。该演练不涉及账号或网页。

加 `--shared-assets` 可在再次升级后撤回一张图的授权，保留第二个主题的旧副本。再向临时主题上传第三张图，移除该主题，立即备份。换配置后先打开留着旧副本的主题，核对两个主题均能读到三张原图，保留原撤回编号，全部素材都需要重新授权。最后用旧版在独立配置中直接导出带有未同步撤回记录的业务，再用新版在另一空配置中导入，先核对旧副本所在主题和草稿。可与 `--interrupt-restore` 同用。

加 `--confirm-original` 同时启用共享图片检查，保留初次建稿时的两份合成原文件。对新版和旧版分别导出的备份，在恢复后先验证拒绝错图，再用匹配的原件只确认一张。核对已撤回的封面没有直接授权入口、跨主题图序与授权正确、工作稿和任务未变化。只在临时业务中执行。

### 仅用本地草稿的 Mac 窗口演练

在有图形会话的 Mac 上，先核对新旧应用的文件来源、签名和完整构建提交。使用装有 Playwright 的项目工作树与桌面开发所用的 Node。旧包、当前包及临时数据必须分别存放。设置 `OLD_APP`、`OLD_BUILD`、`NEW_APP` 和 `BUILD` 后，在仓库根目录运行。

```sh
"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/local_writing_window.py \
  --app "$NEW_APP" --built-from "$BUILD" \
  --legacy-app "$OLD_APP" --legacy-from "$OLD_BUILD" \
  --desktop-node "$(node -p 'process.execPath')"
```

[本地脚本](local_writing_window.py)用旧包创建两个主题，写入同名同编号草稿和两张合成图片，按相反顺序编排。新版在另一份空配置中恢复并保持业务暂停。随后依次打开新版、旧版、新版的真实 Electron 窗口。每次启动前和关闭后都在隔离环境运行 `./.hermes/bin/hermes gateway stop`，临时入口指向当次应用自带的启动器。程序核对用户目录、实际执行文件及网关启动记录。

[窗口步骤](package-writing.mjs)只进入本地内容编辑器。用文件选择器检查错图、取消和单张确认，修改标题并保存。退回旧版后补写一句正文，等待自动保存，再次升级时核对正文、粗体、封面、图序和授权提示。每次退出后用独立的包内进程核对两份工作稿、素材授权编号及数据库，确认没有提交审核、排期或生成写入许可。窗口会使用键盘和焦点，请勿在演练期间操作这些窗口。

使用空白配置、独立桌面数据目录、模拟钥匙串和只放行本地回环的代理设置。无需提供模型、账号或外发资料。该入口不运行平台演练，不能证明平台授权、页面变化暂停或外发功能通过。

新包支持首次保存前的本机暂存时，可加 `--first-input`。最后一次打开新版时，另写一篇临时笔记，切回原稿，在列表确认本机暂存，重新加载窗口以清空内存里的编辑器，再从「内容 → 草稿」查看本机记录。将临时笔记移入本机回收站并撤销删除，打开核对内容后才点击保存。独立读库检查只有指定主题新增了一份修订号为 1 的工作稿。

加 `--backup-drafts` 会同时执行上述检查。窗口重新加载后从设置进入备份，先核对未同步提示，再选择「仅备份后台已保存内容」，从提示打开原稿。工作稿首次保存后再次备份。根据窗口显示的两个文件名，在两份新的空配置中分别还原并读库。两份备份都应保留原工作稿，只有第二份应包含新稿。还原后图片仍须重新授权，业务保持暂停。只使用临时业务目录。

加 `--draft-conflict` 会启用上述备份步骤。在临时笔记首次保存后，通过同一个应用包的另一个进程，使用相同隔离配置在后台更新正文。前台修改标题，保存冲突后打开对照。后台再次修改时，旧对照必须失效。刷新后先取消放弃，再保留两版，打开副本核对本机输入。最后在原目录和恢复后的独立目录中分别检查两份稿件及其来源，确认不产生审核稿或执行任务。

## 创作卡跨版本迁移

在仓库根目录使用独立测试环境运行 `"$__HERMES_TEST_PYTHON" -B evals/operations_platforms/creative_transfer_rollback.py`，需要已有提交 `19ee85e35d`。六个隔离进程依次在旧版创建带三张授权图片的本地测试稿、新版导出、旧版拒收格式 8、新版独立还原、旧版回读已恢复的稿件、新版核对原账号并人工关联及审核。检查配图顺序、逐张授权、响应丢失重试和零外发许可。训练模型用本地响应，禁止联网。

## 业务备份中断与旧版读取

从仓库根目录，使用项目测试环境执行以下命令。需要本地 Git 历史包含 v0.3.0 的提交 `1992246c0c`，不会切换工作树、下载依赖或连接真实平台。

```sh
scripts/run_tests.sh tests/plugins/test_operations_portable_effects.py
"$__HERMES_TEST_PYTHON" evals/operations_platforms/portable-rollback.py
```

第二条命令在临时目录生成两主题业务及一条已领取的测试评论。首次导入会在第一个主题文件落盘后强制终止子进程，要求原目录看不到半个业务。再次导入必须保留两个暂停主题和一条待核对记录。脚本从指定提交解出原版运营插件，在单独进程验证旧插件能打开普通目录，拒绝受保护目录和新版备份。新版重开后检查数据库完整性和队列。该演练不覆盖旧桌面安装包、真实硬件断电或外部平台结果。

当前评论收到页面变化回执且已明确进入提交阶段时，仅保留原目标待核对，恢复后不冻结其他笔记。脚本另用格式 3 模拟图文发布改版，以及旧版缺少命令关联的评论暂停记录。首次导入中断后，原目录须保持完整。再次导入时保留原动作和页面两项待核对记录。使用 `1992246c0c` 与 `a410f5708e` 的旧插件分别验证新目录和备份被拒绝。新版需先核对原动作，再独立确认页面。核对后命令与许可表均为空。

格式 6 场景在同一主题接手两条公开评论，生成日报后人工登记其中一条。先在首个主题文件落盘时中断恢复，再重试检查业务暂停、仍有一条迁移待核对、日报原文及一份补充完整。用 `1992246c0c` 与 `061d005e67` 两份旧插件分别检查普通目录可打开，新备份和受保护的恢复目录均拒绝读取。

## 写入领取与断线验证

在项目测试环境中设置 `HERMES_PYTHON` 指向测试解释器，用 Node 22 从仓库根目录执行。无需账号、网络、手机或运行中的 Gateway。

```sh
node evals/operations_platforms/write-attempts.mjs
node evals/operations_platforms/write-attempts.mjs --lost-preparation
node evals/operations_platforms/write-attempts.mjs --chrome-metrics
node evals/operations_platforms/write-attempts.mjs --chrome-comment-drift --chrome-publish-drift
node evals/operations_platforms/notification-handover.mjs
node evals/operations_platforms/notification-handover.mjs --web
node evals/operations_platforms/notification-handover.mjs --reply-check
node evals/operations_platforms/notification-handover.mjs --step-progress
node evals/operations_platforms/notification-handover.mjs --stop-preparation
node evals/operations_platforms/notification-handover.mjs --lost-like-permit
scripts/run_tests.sh tests/plugins/test_operations_write_attempts.py tests/plugins/test_operations_comment_receipts.py tests/plugins/test_operations_message_review.py
```

[联测脚本](write-attempts.mjs)在临时工作区创建已审批的测试稿。两个模拟客户端并发调用实际账号轮询，服务端只交付一个写入尝试，另一个客户端能看到占用原因。运行生产版桌面许可校验、主进程持久日志和发布页面脚本。记录 JSDOM 合成发布控件接收的事件数量，不访问外部平台。

`--lost-preparation` 增加发布和主动评论各一轮。领取后停止原窗口的心跳，实际等待 16 秒。在另一个主题从轮询取得占用引用，确认切换前没有结束入口。按原主题和动作编号在对应发布或评论列表定位唯一记录，切回后确认结束原准备，再尝试重复确认及让原窗口申请许可。两轮均应零许可、零点击、没有执行回执或新任务，保留原来的一次扣费和人工结束记录。配套接口测试使用 `scripts/run_tests.sh tests/plugins/test_operations_stop_preparation.py`。

`--chrome-comment-drift` 另启本地离线 Chrome，使用合成账号、搜索列表和原帖。每次只响应两个本地 GET 请求。点击收起的评论框后，页面延迟替换编辑器并显示发送和取消按钮。发送控件的文字与用途冲突时，要求零输入、零许可、零发送。换一个目标和写入尝试，核对新编辑器已聚焦、仅写入纯文本、申请新许可、点击一次发送并收到唯一回执。再在返回许可前改变控件角色，要求不点击发送、只核对原结果。每次向实际私有接口提交回执后，用独立的数据库查询核对许可、扣次、动作与租约数量。

`--chrome-publish-drift` 使用隔离的离线 Chrome，在本地响应账号首页、历史作品页和图文编辑页的 GET 请求。进入编辑页时向后端报告账号未知。测试稿带有一张本地图片。普通发布先核对控件文字和用途冲突，再测试许可返回时按钮角色变化。检查图像已加载、正文已填好、两轮发布点击均为零。第一轮无许可，可单独解除暂停。第二轮通过同一浏览器会话额外读取一次账号首页并同步身份，取得一份许可，按钮变化后只能核对原结果。重复恢复不会生成新命令。视觉操作的坐标与控件变化另由桌面组件测试覆盖。

两项改版演练都会从空白分页查询暂停提醒，用提醒中的原动作编号重新读取一条记录。图文发布还会核对排期列表与发布记录的提醒是否一致。许可发出前经人工确认解除暂停后，列表不再提示。结果未知时，恢复请求被拒绝，提醒仍指向原记录。

在迟到发布回执核对成功后，脚本还会重复请求一次作品读数、重放读取回执，检查只有一条样本，原发布许可及扣次未增加。默认通过 JSDOM 读取。加 `--chrome-metrics` 需要本机已安装 Chrome，使用隔离的离线上下文、合成登录与作品页面和测试策略，运行桌面浏览器执行入口，仅接收两个本地响应的 GET 请求。期望点赞为 0、评论为 27，「1.5万」收藏不入库。真实页面、平台授权和手机原生读数均须独立验证。

第 3 或第 4 版[收件应用联测](../../apps/android-share/README.md#离线联测)可追加 `--phone-metrics` 和 ADB、APK 的绝对路径。在专用模拟器用系统分享传递合成文本，核对手机与网页的不同计数、旧接口隔离、失焦、重复读取和撤回。模拟 USB 枚举与确认框答复，实际调用前台应用、内容提供程序、桌面会话及私有接口。

[交还后的通知核验](notification-handover.mjs)需要本机 Chrome。脚本先用合成通知走私有接口生成、批准并排队一条回复。默认通过手机接管接口暂停账号，加 `--web` 则先验证网页接管的空闲检查不会改变原请求，再明确接管。两组均在离线页面加入人工回复，再交还账号并重新打开主题。定时任务、直接执行和旧重试都不能发出写入。桌面只读核验应找到原回复，检查输入、点击、提交、许可均为零，额度记录只有最初排队的一次。接管请求与人工回复为测试输入，不依赖实体设备，不连接第三方平台。

`--step-progress` 在离线通知中批准点赞和回复。另一个窗口从占用提示取得原消息编号。桌面在合成页面点一次赞，回复许可响应丢失后停止，发送按钮点击次数为零。平台证据仅确认点赞，回复留在待核对。先验证不能直接重试，再由网页服务登录检查，模拟原评论出现人工回复，通过一次只读核对办结。核对结束时应有两次独立许可、一次额度消耗。

`--stop-preparation` 与 `--lost-like-permit` 分别在第一个许可之前和点赞许可之后关闭合成通知页。两轮都实际等待 16 秒，再由第二个窗口检查占用并从原通知发起操作。未授权时整份方案应退回待审核，旧窗口的许可申请和迟到的回执均被拒绝。已经发放点赞许可时，第二个窗口不能结束准备，原窗口无法继续领取回复许可。两轮均检查下一次调度没有重发，原额度消耗仍为一次。接口和并发测试见 `scripts/run_tests.sh tests/plugins/test_operations_stop_notification.py`。

使用 `--reply-check` 测试已交给手机的回复。从临时业务的实际收件、审核和预览接口创建原通知及显示回执，手机来源与显示结果为合成输入。离线 Chrome 依次展示未找到回复、作者不符、嵌套在其他评论下、两个相同候选和唯一匹配。前四轮应保留手机接手状态，最后一轮才办结。每轮重新打开通知页，核对无输入、点击、提交、写许可及互动扣次。执行调度后不得出现第二条回复命令。

| 故障注入 | 实际接收事件 | 核对期望 |
|---|---|---|
| 服务端登记许可后丢失响应 | 0 | 保持未知，重放请求不能取得第二次许可 |
| 合成控件收到发布事件后丢失响应 | 1 | 先未知，再接受原动作的迟到证据，不再点击 |
| 一次评论许可下两个相互矛盾的编号，重复投递两份回执 | 1 | 两个编号保留，原动作进入待人工核对，不重发 |
| 合成页面收到一次评论事件，只显示发送前已有的同文旧编号 | 1 | 原任务和另一个客户端的只读核对均保持未知，许可与扣次各一次 |

发布演练还核对原日志重开后未完成状态。主动评论演练增加第三个并发客户端。许可请求绑定原帖和已有评论编号，页面加入一个当前账号的同文新评论后，分别让迟到回执到达、让网页核对完成但丢失最终回执。后一种情况强制到期，重新打开工作区，只用已保存的核对证据确认结果。许可响应丢失时页面收到零次评论，保持未知。

许可响应丢失后，由另一客户端领取只读任务。第二个隔离页面在打开原帖时才显示一条同账号同文旧评论。验证页面只打开笔记、读取评论，详情记录候选编号并要求人工判断，原动作仍未知，两个页面合计收到零次发送。每轮只有一次写任务领取、一次许可、一次额度记录，重复回执不改变结论。客户端均使用桌面协议，未验证真实 Android 执行、外部平台投递或跨电脑并发。

## Android USB、Wi-Fi、手动接管和原图导出的离线验证

使用第 2 至 4 版[营运收件 APK](../../apps/android-share/README.md#离线联测)和专用模拟器时，给 `article.mjs` 追加 ADB 与本地测试 APK 两个绝对路径。它会把 Chrome 的正文教学连接到 Android 的系统分享入口。手机先分享时在桌面保存后核对，网页先保存时在手机接收后核对。对同一事件读取两次只产生一条记录。带查询参数的链接和未同意读取的页面不能提供摘要。模拟器操作若超过窗口心跳有效期，先检查旧授权失效，再重新搜索。测试只使用拦截的合成网站和临时业务库。

第 4 版请在两个路径后加 `--localized`，同时验证 `/post/` 与 `/ja/post/` 的正文示范和登记。目录和文章类型均须匹配。测试会尝试读取同编号的 `/ko/post/`，确认网页未提取内容、手机没有登记。无设备时省略所有参数，四种网页组合都会执行。

T20 在 [合成 ADB 服务](android-usb.mjs)中验证解绑清理。导出一次图片，换线接管并恢复后解除绑定，重新读取本机登记，检查原配置可以查看清理摘要，其他配置看不到，已核对的副本记录清空且没有第二次写入。[跨窗口测试](../../apps/desktop/electron/android-wifi.test.ts)另覆盖解绑时仍在扫描、撤销后续租、取消解绑、未决传输、人工接管和配置删除。此处只验证应用内撤销。系统级调试授权和手机端原文件仍由用户管理。

手机应用关联与示范的验收使用独立的 [Android 教学场和专用模拟器](android-lab/README.md)。下列合成设备测试可以单独执行。

T07 使用[营运收件的 Android 分享与合成网页联测](../../apps/android-share/README.md#离线联测)。这条路径还验证两种到达顺序、缺少评论编号、审核和单次回复回执。用 `scripts/run_tests.sh tests/plugins/test_operations_shared_inbox.py` 验证并发上报、账号和主题隔离、撤回和防重。

在已安装工作区依赖的机器上，从仓库根目录使用 Node 22 执行。第一条使用本机 Android SDK 的 ADB 客户端。第二条会打开独立的 Electron 窗口。第三条需本机有 `/bin/sh`、`sha256sum` 和支持 `-n` 的 `mv`。均无需启动 Gateway、连接手机或登录平台。

```sh
node evals/operations_platforms/android-usb.mjs
node evals/operations_platforms/android-ipc.mjs
node evals/operations_platforms/android-files.mjs
```

若 ADB 不在 PATH 中，给第一条命令追加本机可信的 `platform-tools/adb` 绝对路径。

- [客户端验证](android-usb.mjs)启动仅监听 127.0.0.1 临时端口的合成 ADB 服务。实际 SDK 客户端执行设备命令时强制指向这个端口。测试检查枚举、选中传输、系统版本、画面确认、单帧返回、断线和过期请求，拒绝未知操作。正常的 5037 端口不会用作目标。无线部分使用合成网卡和固定示例地址，只向同一回环服务发送请求，验证配对码经标准输入传递、配对回复、无线调试服务名选择、硬件标识、一次预览与解绑。测试不会向示例局域网地址发出配对请求。
- 客户端验证还在回环服务中接收 ADB shell v2 原始输入包，逐字节比对合成图片，并按收到的字节计算回读摘要。回环服务不执行收到的命令。
- 接管验证从无线连接开始，在 USB 重连后检查暂停仍有效，结束接管时核验前台应用，旧票据不能再次查看画面。窗口验证会插入锁屏事件，等待同一窗口的限流周期结束后重新连接。两段都使用合成的账号接管回复。独立运行 `scripts/run_tests.sh tests/plugins/test_operations_phone_control.py tests/plugins/test_operations_message_review.py` 验证实际私有后端、并发互斥、晚到请求、旧写入拦截和登录复核。设备侧单测见 `electron/android-control.test.ts`。
- [窗口验证](android-ipc.mjs)打包实际 preload 与主进程手机接口，使用临时 Electron 数据目录、沙箱渲染器和上下文隔离。测试替换设备适配器，模拟私有素材接口和系统确认回复。校验当前配置、非法方法、确认流程、单帧结果、原图导出、断开、远程连接拒绝，以及无线配对、锁屏撤销通知和解绑。默认要求真实系统焦点。无活动桌面焦点时可显式追加 `--simulate-focus` 覆盖失焦拒绝和模拟前台两条路径，单独记录该结果。
- [文件验证](android-files.mjs)把生成的命令限定到本机临时目录，用本地 POSIX shell 执行，检查二进制写入、摘要、同名目录冲突、文件被改动和残片清理。未验证 Android 系统工具的兼容性。
- 上述测试使用合成手机数据。没有实测系统授权弹窗、厂商锁屏差异、驱动、真实截图、物理拔插或两台电脑。桌面侧可用 `vitest run electron/android-export.test.ts electron/android-wifi.test.ts electron/android-usb-session.test.ts electron/android-usb.test.ts electron/window-connection-route.test.ts src/plugins/operations/accounts.test.tsx` 覆盖并发与状态转换。用 `scripts/run_tests.sh tests/plugins/test_operations_workspace_http.py` 验证私有图片接口的作用域、原图和撤回行为。

接口参考 [ADB 命令与 libusb 的差异](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)、[Android 的单帧读取](https://developer.android.com/tools/adb#screencap)、[系统状态诊断](https://developer.android.com/tools/dumpsys)及 [Electron 的 IPC 发件窗口校验](https://www.electronjs.org/docs/latest/tutorial/security#17-validate-the-sender-of-all-ipc-messages)。系统状态文本依赖 Android 版本和厂商实现，遇到无法识别的输出应停止。锁屏与前台字段分别参考 [KeyguardServiceDelegate](https://android.googlesource.com/platform/frameworks/base/+/master/services/core/java/com/android/server/policy/keyguard/KeyguardServiceDelegate.java) 和 [DisplayContent](https://android.googlesource.com/platform/frameworks/base/+/master/services/core/java/com/android/server/wm/DisplayContent.java)。


[Android 无线调试设计](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/dev/adb_wifi.md)区分配对服务与连接服务。此原型通过配对回执核对设备标识，仅匹配选定手机的 `_adb-tls-connect._tcp` 服务。隔离测试只模拟 ADB 服务端协议，不验证手机侧的认证握手、系统信任记录、实际网络发现、厂商设备标识格式或 Windows 兼容性。

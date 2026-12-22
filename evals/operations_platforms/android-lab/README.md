# 离线 Android 营运教学场

这个测试应用将搜索三个虚构条目和填本地草稿分开。它不联网，没有发布、登录、支付或私信功能。用户点「向电脑展示这次示范」才允许读取一次示范的结构化结果，点具体试跑方式才允许电脑执行该方式一次。切换账号、清空、失焦、进入后台和超时都会使原许可失效。示范和草稿仅留在应用内存。桌面业务库会单独保留脱敏的学习记录，删除方法见[使用说明](../../../docs/user-guide.md#关联手机应用与示范学习开发版)。

## 构建

在仓库根目录执行。需要 JDK 17、Android SDK Platform 36、Build Tools 36.1.0、`zip` 和 `shasum`，并设置 `JAVA_HOME`、`ANDROID_HOME`。

```sh
bash evals/operations_platforms/android-lab/build.sh
```

脚本仅在新临时目录内编译，调用 SDK 的 `apksigner` 验证签名。最后一行给出 APK 的 SHA-256 和绝对路径。每次生成新的测试密钥，不能用新包原地覆盖另一个密钥签出的旧包。测试密钥和 APK 都不纳入版本库，不可作为发布密钥。真实桌面使用时请在首次关联或重连后选择与安装时同一个可信 APK。桌面比较已安装基础包和所选文件的摘要，不上传 APK。摘要相同只说明字节一致，不能证明文件来源。

## 专用模拟器验收

首轮在 Apple Silicon 上使用 Emulator 37.3.10、Platform Tools 37、`system-images;android-30;aosp_atd;arm64-v8a`、Pixel 6 配置和空白临时目录。需要已安装并获许可的 SDK 组件，以及本项目已激活的测试环境、Node 22 和工作区依赖。先按仓库约定隔离运行环境。以下命令只适用于测试机，保证 17431、5676、5677 端口空闲，勿连接实体设备。在同一个终端依次运行，将 `APK` 设置为上一步生成的绝对路径。

```sh
export HERMES_PYTHON="$__HERMES_TEST_PYTHON"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"
lab="$(mktemp -d)"
export HOME="$lab/user" ANDROID_USER_HOME="$lab/home" ANDROID_AVD_HOME="$lab/avds"
mkdir -p "$HOME" "$ANDROID_USER_HOME" "$ANDROID_AVD_HOME"
export ANDROID_ADB_SERVER_PORT=17431 ADB_LOCAL_TRANSPORT_MAX_PORT=5553
export ADB_MDNS_AUTO_CONNECT=0 ADB_MDNS=0 ADB_LIBUSB=0
unset ADB_SERVER_SOCKET
"$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd -n OPLessonATD \
  -k 'system-images;android-30;aosp_atd;arm64-v8a' --device pixel_6 \
  --path "$ANDROID_AVD_HOME/OPLessonATD.avd" < /dev/null
adb -P 17431 --one-device OPLesson_NoPhysicalUSB start-server
"$ANDROID_HOME/emulator/emulator" @OPLessonATD -port 5676 -no-window -no-metrics \
  -no-boot-anim -no-audio -no-snapshot -no-sim -gpu off -feature -Vulkan -cores 1 \
  -memory 2048 -skin 480x800 -dns-server 127.0.0.1 -http-proxy http://127.0.0.1:9 \
  > "$lab/boot.log" 2>&1 &
adb -P 17431 -s emulator-5676 emu avd name
adb -P 17431 -s emulator-5676 shell getprop sys.boot_completed
```

等待设备名为 `OPLessonATD`，启动状态为 `1`。脚本固定使用专用端口与模拟器，拒绝真实手机。测试前会核对模拟器标志和 APK 摘要，重新启动教学场，将显示密度临时调至 160，结束时恢复默认值。

```sh
adb -P 17431 -s emulator-5676 install -t "$APK"
node evals/operations_platforms/android-lab/transfer.mjs "$ANDROID_HOME/platform-tools/adb" "$APK"
for mode in search title summary; do
  node evals/operations_platforms/android-lab/exercise.mjs \
    "$ANDROID_HOME/platform-tools/adb" "$APK" "$mode" || break
done
# 以下三轮顺序执行，需从尚未存过卡的测试 APK 开始。每轮使用独立的桌面测试目录。
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" title web
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" title before
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" summary phone
adb -P 17431 -s emulator-5676 emu kill
adb -P 17431 kill-server
```

- [验收脚本](exercise.mjs)用 Android 原生控件模拟用户示范「山野」「海岸」，要求两次结果能归纳出同一操作。用未参与示范的「书店」试跑。搜索结果应为「书店一日」。三轮草稿分别为空、书店一日、在窗边读一本书。摘要场景故意丢弃调用返回值，必须经 `pending → finish → verified`，调用次数仍为 1。
- 桌面生产代码不列出模拟器。验收脚本模拟 USB 枚举和确认回复，将传输路由到指定模拟器，实际运行主进程会话、ADB 读取、安装包与前台识别、教学场应用、私有路由和隔离工作区数据库。使用 FastAPI TestClient，不启动 Gateway。它没有验证物理连接、实际 Mac 确认弹窗、桌面窗口焦点或第三方 App 兼容性。
- [教学接口](LessonProvider.java)只对 Android shell 提供固定投影、一次性试跑和经确认的本地练习卡保存，校验调用方及前台状态。试跑的操作名和一次性编号受限。产品代码不使用测试脚本里的控件树转储或点击坐标。参考 Android 的 [ContentProvider 权限说明](https://developer.android.com/guide/topics/providers/content-provider-creating)、[包清单输出](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/services/core/java/com/android/server/pm/PackageManagerShellCommand.java)、[content 命令](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/cmds/content/src/com/android/commands/content/Content.java)和[模拟器命令行参数](https://developer.android.com/studio/run/emulator-commandline)。

## 确认期间切换主题

使用上文已核对的专用模拟器。分别装好教学场和收件应用，把 `APK` 和 `INBOX` 设为各自的本机路径。以下两条命令只需要第一台模拟器。

```sh
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" title switch
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --switch-review --lose-receipts
```

第一条在试跑预约后、调用手机前，用私有接口切换主题再切回。预期手机试跑调用、存卡、写入许可和外部命令均为零，原预约保留待核对。第二条在最终评论确认期间执行同样的切换。旧请求和它的自动回执查询都应被拒绝，数据库中没有新分享、动作或命令。之后三条独立的新分享另做丢包验证。窗口切换和点击确认由夹具模拟。

### 试跑和存卡前的最后一次核对

在安装好教学场 2.0 的专用模拟器上运行。使用手机练习板尚未存卡的测试配置，脚本不会清理已有卡。每次运行使用独立桌面目录，系统确认框和 USB 枚举由夹具提供。主题切换使用真实私有接口，停止共享使用教学场的「停止并清空」。在原请求已经返回后台结果、尚未交给桌面主进程时插入这些操作。

```sh
for scenario in switch trial-late trial-stop claim-stop guard-switch guard-late guard-stop before; do
  node evals/operations_platforms/android-lab/exercise.mjs \
    "$ANDROID_HOME/platform-tools/adb" "$APK" title "$scenario" || break
done
```

| 场景 | 中断位置 | 预期 |
| --- | --- | --- |
| `switch`、`trial-late` | 试跑预约返回前、随后状态查询返回前切换主题再切回 | 试跑调用为零，预约保留待核对 |
| `trial-stop` | 试跑前查询状态时停止共享 | 试跑调用为零，不存卡 |
| `claim-stop` | 已领取，尚未请求存卡许可时停止共享 | 无存卡许可，原设备可以取消未授权的领取 |
| `guard-switch`、`guard-late` | 许可返回前、随后状态查询返回前切换主题再切回 | 一份许可，存卡调用和回执均为零，只允许核对 |
| `guard-stop`、`before` | 许可返回前停止共享或丢弃许可响应 | 一份许可，不取消、不重发 |

存卡场景先做一次正常试跑。除检查数据库外，还要从 Android 调用总数中减去这次试跑，并独立检查手机上的卡片数。两项都应为零。之后可按下文用不同的素材验证正常存卡、撤销未授权领取和双机竞争。

## 同一窗口连接两台模拟器

先按上文启动 OPLessonATD 和专用 ADB，保留端口 5678、5679 给第二台。部分镜像的默认硬件序列号相同，第二台要用模拟器参数指定独立身份。产品侧仍按实际设备标识排他，脚本发现相同标识时拒绝继续。

```sh
"$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd -n OPLessonPeer \
  -k 'system-images;android-30;aosp_atd;arm64-v8a' --device pixel_6 \
  --path "$ANDROID_AVD_HOME/OPLessonPeer.avd" < /dev/null
"$ANDROID_HOME/emulator/emulator" @OPLessonPeer -android-serialno OPLessonPeer02 \
  -port 5678 -no-window -no-metrics -no-boot-anim -no-audio -no-snapshot -no-sim \
  -gpu off -feature -Vulkan -cores 1 -memory 2048 -skin 480x800 \
  -dns-server 127.0.0.1 -http-proxy http://127.0.0.1:9 > "$lab/peer-boot.log" 2>&1 &
adb -P 17431 -s emulator-5678 emu avd name
adb -P 17431 -s emulator-5678 shell getprop sys.boot_completed
```

确认两台名称分别为 `OPLessonATD`、`OPLessonPeer`，开机状态均为 1。将 `INBOX` 设为同一个第 3 或第 4 版[收件 APK](../../../apps/android-share/README.md)的绝对路径。以下步骤要求本机已安装 Chrome，仅由本地夹具提供页面。

```sh
for port in 5676 5678; do
  adb -P 17431 -s "emulator-$port" install -t "$INBOX" || break
done
node evals/operations_platforms/write-attempts.mjs --chrome-metrics --phone-metrics \
  "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone
```

两台模拟器在同一桌面会话管理器中独立连接，第二次扫描时第一台应显示占用。并发读取同一作品的两份分享并重放，期望两条独立记录（31 和 19）和一条网页采样（27）。撤回第一条并断开该设备，第二台仍能核对。USB 列表、窗口焦点与用户确认由脚本提供，应用安装、系统分享、前台核验、ADB 读取和本地业务记录实际运行。结束后先执行 `adb -P 17431 -s emulator-5678 emu kill`，再按上文停止第一台和专用 ADB 服务。

第 4 版收件应用还可在同一桌面会话中核对文章分享。请在关闭两个模拟器之前运行以下命令。

```sh
node evals/operations_platforms/article.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone
node evals/operations_platforms/article.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --region-articles
```

脚本用离线 Chrome 在 `/ja/post/` 完成教学、预览与确认入库。两台手机分别从 Android 的分享页面允许电脑核对同一网址。对照两份桌面接收提示与资料库的编号，要求两次并发读取和重复读取后均为两台手机、两条线索、同一来源。撤回第一台的记录，重放应提示已撤回。断开第一台后，第二台的编号与状态不变，资料详情只保留一份分享。

第二条使用日语搜索结果区和单独标记的正文区。实际接收分享前，先验证结果区外的推荐链接无法获得正文许可。此用例也可追加 `--last-slot` 演练两个终端争用最后一个名额。

### 栏目文章与双机分享

在两台测试模拟器中安装同一份第 10 版「营运收件」。沿用上面的隔离环境和测试 Python，执行以下命令。

```sh
node evals/operations_platforms/article.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --collection-articles
```

离线 Chrome 的社区与论坛都提供同编号的作品。仅社区完成正文教学与入库。手机先拒绝编辑、搜索、私有目录及带查询参数的链接。接着允许核对论坛文章，桌面应在登记前拒绝。最后用两台手机分享同一社区文章，检查两条独立回执、同一来源、重放和单独撤回。只有明确收到限流且本次未执行的响应，脚本才按返回的等待时间再读一次。真实 USB、无线网络、平台账号和真人点击待验。

本轮还会在撤回前取第一条线索的复用确认，改用第二条线索提交必须被拒绝。再撤回第一条线索，提交原确认也必须被拒绝。然后用仍在的线索打开[长期复用面板](../phone-material.mjs)。丢弃加入成功的响应，查询次日可用资料只有原先保存的这一篇。点「重新核对复用状态」后确认取消长期复用，次日可用资料清空，原文、剩余线索和一次资料扣费不变。面板使用项目组件和本地路由，测试替换宿主控件并拦截网络请求。去掉 `--dual-phone` 可以单独运行一台模拟器的复用流程。

### 手机回复登记与网页防重

启动上文两台专用模拟器，分别安装同一份测试收件 APK。本轮使用第 7 版。从项目根目录运行下列命令。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --phone-reply --switch-review --lose-receipts --compare
```

两台模拟器分别分享同一条完整评论。测试端在原通知模拟人工确认，重复确认须拒绝。两条线索都要显示已登记，撤回第二台线索和重新同步网页后仍保持办结。检查无法重新生成回复方案，命令、许可和回复扣次均为零。另一条独立评论仍在离线页面按审核结果回复一次。手机回复本身由测试输入声明，未操作真实平台。

若要在办结前先分配给一部手机并交还，使用同一环境运行下面的命令。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --phone-reply --assign-reply --switch-review --lose-receipts --compare
```

第一部手机接手后，另一份旧确认应被拒绝。明确未发后交还网页，确认没有恢复原审批，再指定第二部手机。两条线索需同时显示新分工。撤回接手手机的来源后，仍需在原消息核对结果。测试通过私有接口模拟用户确认分工及回复结果，手机没有收到待发送文字。

### 接手手机预览审核过的回复

按上面的双机步骤安装同一份第 8 版收件 APK，将 `INBOX` 设为该 APK 的绝对路径。在项目根目录运行以下命令。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --phone-reply --assign-reply --switch-review --lose-receipts --compare --reply-preview
```

交还后生成合成方案并通过人工审核接口，再交给另一台手机。用两台真实测试实例提供的来源别名检查非接手来源不能准备传送。接手手机开启专用预览，电脑取消一次后仍可确认，最终只读取一次。核对应用内显示的文字、没有分享或标注意图、列表移除及退出到主屏后接收关闭。此时原通知仍须人为确认，不能立即交还。桌面确认及 USB 枚举为测试输入。

### 核对手机填写的实际回复

两台专用模拟器安装同一份第 9 版收件 APK。以下两轮分别检查人工直接接手和已预览方案后再改写的情况。使用测试输入法输入合成英文，网页只使用本地测试页面。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --phone-reply --assign-reply --edited-reply --switch-review --lose-receipts --compare
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --phone-reply --assign-reply --reply-preview --edited-reply --switch-review --lose-receipts --compare
```

[核对脚本](edited-reply.mjs)使用独立只读执行窗口。先在原通知显示先前的方案文字，应保留手机接手。再次核对时显示手机实际输入的文字，应办结。检查收件接口、命令、回执及原通知不含手机输入的文字，五次丢失登记响应各只查一次，另一个评论仍可独立审批。

### 回复核对窗口中断

使用两台隔离的 Android 11 模拟器和第 10 版收件应用，沿用上文的 `ANDROID_HOME`、`INBOX` 及测试 Python 配置。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" \
  --dual-phone --phone-reply --assign-reply --reply-preview --edited-reply --switch-review \
  --lose-receipts --compare --lost-web-check --daily-reply-report
```

再去掉 `--reply-preview`、`--daily-reply-report` 复测手机直接接手。两轮均在离线 Chrome 已匹配实际回复、尚未交付结果时关闭页面。新执行窗口先检查原窗口仍有心跳时保持等待，再等待 16 秒。确认系统没有自动领取新任务后，使用新确认再次只读核对。新读取期间提交旧回执必须被拒绝。检查原分工持续有效、无写入许可、无回复扣费。带日报时还要核对整条评论只计算一次并且只增加一条补充记录。

### 手机回复的日报与补充记录

在本节的双机配置中使用第 9 版收件应用。运行上方带 `--reply-preview` 的命令并加 `--daily-reply-report`，再移除 `--edited-reply` 跑一轮。两轮都在手机显示预览后生成日报，检查两个来源、一轮改派仍只统计一条评论。第一轮通过离线网页核实手机填写的实际回复，第二轮直接登记人工办结。撤回一条来源并重新同步，检查原日报不变，重新读取时出现一份补充，重算结果和当前主题统计一致。

### 核对手机显示回执

使用上节的双模拟器配置和同一条命令，依次测试以下两种中断，每轮只加一个选项。

- `--drop-display-receipt` 在登记显示之前中断请求。电脑只查询一次，随后从待核对列表取消一次、重新核实一次。原手机仍须显示相同编号与内容摘要。
- `--lose-display-ack` 登记成功后丢弃响应。只读查询应找到原记录，不能重复登记。

不加以上选项时，应直接记下显示回执。三轮均要求后台只交出一次回复，确认显示后待核对列表为空，尚不能交还网页。仍须单独确认平台是否已经回复。

### 评论和计数的登记响应中断

使用上文的两台模拟器和第 4 版收件应用。以下命令都从仓库根目录运行，仅在测试进程内丢弃成功响应。

```sh
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --lose-receipts
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --switch-review --lose-receipts
node evals/operations_platforms/write-attempts.mjs --chrome-metrics --phone-metrics \
  "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --lose-receipts
```

[丢包夹具](lost-receipts.mjs)等待私有接口返回再中断响应。第一条用一台模拟器分别登记手机先到、网页先到、缺少评论编号三条线索。第三条由两台模拟器各分享一份作品读数。每个事件只能有一次登记、一次相同请求范围的回执查询。核对成功后再做独立的重放和撤回测试。移除 `--lose-receipts` 可复测正常响应。

第二条在同一窗口连接两台模拟器，同时分享同一条完整评论。检查两份登记提示与列表、网页消息内的手机和线索编号一致，网页消息只有一条。撤回时切换主题再切回，旧确认须被拒绝，重新读取后仅撤回第二台的线索。另验证网页先到和缺少评论编号。四次登记分别丢弃一次成功响应，查询必须返回原事件的编号。最后在本机合成网页中分别批准两条完整通知，每条只提交一次，缺少编号的线索不提交。

若已安装本机 Chrome，在第二条命令末尾加 `--compare` 可验证人工对照。本轮使用第 6 版收件 APK。程序为缺编号线索加入同一笔记的两条合成网页通知，在离线 Chrome 运行桌面来源列表和对照面板。先取消第二条，再确认第一条，检查列表仍为人工核对、网页来源数不变，最后撤销对照。按钮、确认框和时间格式由测试适配，业务数据经临时私有路由往返。

### 两台手机共用最后一个名额

保持上述设备、收件应用和桌面测试环境，运行以下命令。

```sh
node evals/operations_platforms/article.mjs "$ANDROID_HOME/platform-tools/adb" "$INBOX" --dual-phone --last-slot
```

通过[本地夹具](../article_capacity.py)登记 99 条待核对的合成线索，将其中一条的过期时间设为过去。过期记录仍占用名额。两台模拟器分享同一篇已确认的网页文章，两个线程同时调用私有收件接口。应当只有一方拿到第 100 号，另一方收到已满提示。

脚本丢弃成功响应，桌面必须只读核对一次，取回原设备和线索编号。演练确认清理那一条过期线索后，另一台重新确认登记，拿到第 101 号。重放、撤回和断开后再核对，要求只有一个关联和 98 条待核对记录。额外核对若碰到桌面限流，只在桌面明确返回「本次未执行」和等待时间后再进行。

### 两部手机竞争同一张练习卡

在关闭上述两个专用模拟器前，分别安装同一份教学场测试 APK。将 `APK` 设为用 `lesson` 构建的路径。使用两台教学场均未保存过的同一组素材。末尾参数 `q0`、`q1`、`q2` 分别代表山野、海岸、书店，默认 `q2`。脚本先在两台机器分别用另外两张卡示范，再在保留卡上进行独立验证。

```sh
for port in 5676 5678; do
  adb -P 17431 -s "emulator-$port" install -t "$APK" || break
done
for mode in duo-web duo-phone; do
  node evals/operations_platforms/android-lab/exercise.mjs \
    "$ANDROID_HOME/platform-tools/adb" "$APK" title "$mode" q1 || break
done
```

[双设备脚本](dual-board.mjs)使用同一个桌面窗口的两个连接。两个存卡请求均到达后，两个线程竞争实际私有接口。网页练习板由同一张卡的本地请求模拟，分别先于或晚于双机请求进入。每轮只有一个领取成功，另两个请求都被拒绝。

- `duo-web` 要求实际 Android 存卡调用为零。
- `duo-phone` 在获准设备存卡后丢弃调用返回值。先断开并重启该手机上的教学场，再连接并重复查看卡片。核对原手机回执两次后，两端都应能看到同一条已保存记录，Android 端总共只新增一张卡。

两轮均要求一份许可、一份回执，不能遗留持有中的租约或在途提交，不能创建第三方平台命令。受限流影响时只允许查询进度。不要在同一台设备上反复测试已保存的素材。

## 待审核稿件的单次预览

按上方专用模拟器步骤启动 Android 11，安装[第 5 或第 6 版营运收件](../../../apps/android-share/README.md#离线联测)。使用绑定到模拟器的独立 ADB 服务，不使用真实用户资料。

```sh
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK"
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --lose-response --expire
```

脚本用隔离业务库创建合成稿件，运行桌面 USB 会话和私有接口，在手机端真实打开一次写入管道。检查取消、同一许可重用、切后台清空、下一次授权拒绝旧编号、确认过程中改稿和摘要错误。第二条还丢弃写入响应，要求只查回执，实等 91 秒核对前台自动清空。仅在测试模拟器用控件树读取合成文字。USB 枚举和桌面确认由测试输入，未验证原生确认框、真机或真实无线连接。

### 手机标记稿件修改建议

安装第 6 版「营运收件」，在同一专用模拟器运行下面两轮。第 5 版仍使用上方纯预览流程。

```sh
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback --body-mark --lose-response --expire
```

第一轮在标题上标记「核对事实」，第二轮给末尾带图的稿件标记正文第 2 行。先检查手机未主动共享时无法读到建议，再在桌面取消一次、同意一次。核对列表中每版每次仅登记一条，第二轮丢弃登记响应后只读回执。重新连接测试会话，在电脑确认框打开时通过写稿接口提交修改后的标题。漏核对建议应返回 409 且不写历史，确认后只替换一次，旧版本读取返回 400，新版本没有旧标记。预览结束后原共享关闭，两轮均无发布命令和许可。

两条命令都可加 `--editor`。需要本机 Chrome。脚本从临时业务的真实接口取回原稿、素材和建议，使用断网的 Chrome 运行桌面 Tiptap 编辑器、建议面板和提交选项。桌面外壳控件与状态读取使用测试适配。检查点击定位前滚动位置不变，点击后选中对应文字并滚到编辑区，且没有写入、自动保存或外部请求。再核对更新按钮初始禁用，勾选后由浏览器返回建议版本供本机测试进程交审。省略 `--editor` 时由脚本直接传回建议版本。

### 用打包版桌面核对手机文章

按上文启动专用模拟器 `OPLessonATD`，只在该模拟器安装第 10 版收件 APK。使用[配套预览包](../../../docs/architecture/05-acceptance.md#v040-栏目教学与手机文章预览)留存的同一份 `share.apk`，重新编译的测试包签名不同。设置 `NEW_APP`、`OLD_APP`、`INBOX` 为验签后的新应用、原始 v0.3.0 应用及 APK 的绝对路径。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_website.py \
  --app "$NEW_APP" --built-from 3e7c0b0f8e7a8843771e1d965288fc9059a08d88 \
  --desktop-node "$(node -p 'process.execPath')" --collection-articles --loading --trial \
  --adb "$ANDROID_HOME/platform-tools/adb" --apk "$INBOX" --simulate-focus --legacy-app "$OLD_APP"
```

首次启动在隔离网页上完成栏目搜索和正文教学。重启后核对 Android 分享的同编号论坛文章，桌面应拒绝并断开。重新连接并再次验证 APK，接收社区文章，再核对一次。要求只有一条手机线索、一份原文和一次资料扣费，旧版和新版运行时都能读回原文。不要同时选择 `--drift`，回退规则将清除正文验证。USB 枚举、窗口焦点、系统确认和网页数据由测试脚本提供，未接入真实平台。

### 用打包版桌面核对手机回复

在隔离环境启动本页的 `OPLessonATD`，安装[本地联测预览](../../../docs/architecture/05-acceptance.md#v040-手机回复联测预览)中的第 9 版 `share.apk`。设置 `APK` 为这份文件的绝对路径，`NEW_APP` 为已验签的 ZIP 解压应用。使用 Node 22 和项目测试解释器，在仓库根目录运行。

```sh
"$__HERMES_TEST_PYTHON" evals/operations_platforms/package_trial.py \
  --app "$NEW_APP" --built-from 061d005e671a09265da04e121cdeec7e687ab126 \
  --desktop-node "$(node -p 'process.execPath')" --adb "$ANDROID_HOME/platform-tools/adb" \
  --apk "$APK" --simulate-focus --reply-check
```

[驱动](../package_trial.py)复用测试窗口的网关启停与隔离目录。[本地夹具](../package_reply.py)在包内生成一条合成通知和待人工审核方案。[窗口操作](../package-reply.mjs)只给临时运营分区提供固定页面。先从模拟器接收线索，在原消息审核并交给手机，确认一次传送。手机显示后填写改写的合成回复，电脑用摘要在原通知核对。模拟器只允许固定的设备查询、当前应用读取和一条校验过内容的预览写入。网页不连接真实平台。

完成后检查真实业务存储，再重启同一配置查看原消息。核对唯一的只读命令、两个来源和零回复扣次。试运营样稿仍使用下节的 `--composer` 模式，不能与 `--reply-check` 一起运行。

### 人工试运营样稿交接

在新的专用 Android 11 模拟器中，使用同一份第 7 版收件 APK 及[离线试稿箱](composer/Composer.java)。用 `bash scripts/build/android-test-apk.sh share` 和 `bash scripts/build/android-test-apk.sh composer` 分别构建，两次输出的 APK 路径分别赋给 `APK`、`COMPOSER`。沿用本页开头的隔离设置及测试 Python，核对模拟器身份后再安装。试稿箱没有网络权限，只核对固定的合成标题和正文。

```sh
adb -P 17431 -s emulator-5676 install -t "$APK"
adb -P 17431 -s emulator-5676 install -t "$COMPOSER"
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback --editor --trial "$COMPOSER"
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback --editor --body-mark --lose-response --trial "$COMPOSER"
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback --editor --body-mark --lose-response --trial "$COMPOSER" --stop-trial
```

核对两个 APK 的安装摘要。先跑普通预览和建议，再用临时业务登记一个人工试运营平台。普通写入地址不能消费试稿编号，电脑取消后仍可选择原稿。确认后只写一次。选择离线试稿箱，先返回再重新选择，明确确认后才启动指定应用。检查接收组件、完整文字、手机清空、未决交接和模拟登记后的列表。确认未产生发布命令和许可。严禁在真实手机或包含真实业务的环境运行。

带 `--editor` 的试稿命令会在离线 Chrome 中加载[工作台样稿与手机面板](trial-report.mjs)。样稿应显示待核对。填完合成作品的日期、账号和链接，勾选前登记按钮不可用。第二轮在临时服务已保存后丢弃一次响应，只允许刷新，不得再次登记。第三轮在试稿箱收到文字后停止试运营，手机面板应提示「仅核对原交接」，不再提供发送按钮。登记后检查试运营保持停止，正文只传送过一次。检查手机连接面板和工作台各自读回的公开链接、日期以及回执版本。通过真实私有路由登记，使用测试外壳控件，未访问作品网址。第三轮已使用第 10 版收件与配套试稿箱验证。

## 在 Mac 测试包中交接人工试稿

使用上方专用 Android 11 模拟器、Node 22、工作区 Playwright 和项目测试解释器。安装[同一构建目录](../../../docs/architecture/05-acceptance.md#v040-手机交接与网页复核预览)的 `share.apk` 和 `composer.apk`。把两份 APK 的绝对路径分别设为 `APK`、`COMPOSER`，将 `NEW_APP` 指向已验签的 ZIP 解压应用。保留专用 AVD 的 `HOME`、`ANDROID_AVD_HOME`、`ANDROID_HOME` 及端口设置。脚本只接受记录在案的两份测试 APK，不连接真实手机。

```sh
run_packaged_trial() {
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/package_trial.py \
    --app "$NEW_APP" --built-from c434aef98d4133d78c41224ec47c1657a7671686 \
    --desktop-node "$(node -p 'process.execPath')" --adb "$ANDROID_HOME/platform-tools/adb" \
    --apk "$APK" --composer "$COMPOSER" --simulate-focus "$@"
}
run_packaged_trial --interrupt
run_packaged_trial
```

每轮用包内运行时创建新的临时业务。先取消一次，再授权交接固定合成样稿。驱动只在电脑已提交待核对记录后转发一次，接收地址必须与前台手机刚生成的试稿编号相符。中断轮丢弃这次写入，要求重启后仍不能重发。正常轮在收件应用选择离线试稿箱，先退回再确认，核对固定文本，在电脑登记合成网址。重启后读取同一回执。模拟 USB 枚举、桌面焦点、系统弹窗和文件选择，手机及业务数据走实际测试应用和服务。每次启动前和退出后停止临时网关。

## 从 Mac 测试包操作离线教学场

先按上文启动两台专用 Android 11 模拟器和 17431 端口的专用 ADB。两台都要安装[本次留存的教学场 APK](../../../docs/architecture/05-acceptance.md#手机存卡复核和传输恢复)，且未存过练习卡。保留上面的临时 `HOME` 和 `ANDROID_AVD_HOME`，否则无法核验模拟器控制台。把 `APK` 设为该 `lesson.apk` 的绝对路径，`NEW_APP` 指向已核对的轻量包解压副本。使用绑定的项目测试 Python 和带 `node:sqlite` 的 Node 22。仅限专用测试环境，不连接实体手机。

```sh
run_packaged_lesson() {
  "$__HERMES_TEST_PYTHON" evals/operations_platforms/package_phone_lesson.py \
    --app "$NEW_APP" --built-from 67c05c64ce1903da8740fe08f10e75d8352032a9 \
    --desktop-node "$(node -p 'process.execPath')" --adb "$ANDROID_HOME/platform-tools/adb" \
    --apk "$APK" --simulate-focus "$@"
}
run_packaged_lesson --stop && run_packaged_lesson
```

[驱动](../package_phone_lesson.py)每轮创建新的临时业务和手动网站。真实 Electron 窗口打开「连接手机」，通过[受限测试连接](../package-lesson.mjs)使用包内主进程、包内后台、实际 Android Activity 和内容提供程序。模拟 USB 枚举、系统确认、文件选择及用户点按。`--simulate-focus` 仅使临时主窗口模拟焦点。模拟器控制台目录只用于检验 AVD 名称，不传给桌面应用。窗口内没有网站发帖或真实账号操作。

两次示范后，用「书店」试跑并核对手机本地草稿。第一轮使用 `OPLessonATD`。在临时主题数据库只读确认存卡许可已经落盘，再在手机上点「停止并清空」。要求存卡调用、实际卡片和回执均为零，桌面只允许核对原回执。第二轮使用 `OPLessonPeer`，检查手机收到的许可属于本轮，实际存卡一次。两轮结束后均由包内新进程核对许可、回执和外部动作表。第二轮使用过的镜像不适合重复做空白练习板测试。

## 练习板回执

在没有保存过「书店」的独立模拟器中，可以按以下顺序对比许可发放前后两种断线。每条命令建立独立的临时业务库，同一轮的手机和网页始终使用同一个库。

```sh
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" title before
node evals/operations_platforms/android-lab/exercise.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" title cancel
```

第一条在已经发放许可后中断，要求没有取消入口，只核对原结果。第二条在领取响应返回前丢包，尚未申请许可。重连后原设备可以确认取消。此时手机存卡调用、许可和回执均为零。重新选择素材、搜索、填稿和允许存卡后，以新编号保存一次。要求恰好一份许可、一张手机练习卡和一份回执，没有未释放的租约。若使用同一模拟器继续双机练习，请改用其他素材。

版本号 2 只在用户另行点击「允许存卡一次或展示原回执」后开放当前卡片。手机只保存演示账号和素材对应的填稿方式、随机编号与回执编号。每个账号每组素材限一次，最多六条。切出应用不会删除已存回执。重新选择原账号和素材即可再次展示。请在电脑核对完毕后再卸载教学场，卸载后手机回执无法恢复。

- `title web` 在本地网页练习板存一张，手机保存调用数为零。
- `title before` 让手机先领取，验证网页无法再领取。在取得许可后、向手机发出调用之前断线。手机保存调用数为零，结果保持待核对。
- `summary phone` 在丢失试跑响应时，先检查待核对列表中有且仅有对应试跑。随后在手机存卡后丢弃响应，关闭桌面连接并重启教学场。重新连接应只查到这张卡。展示回执并核对成功后，待核对列表清空，手机保存调用数和手机卡片数都为一。上述脚本不操作真实网站或平台账号。

## 素材传输与换线

在仓库根目录使用测试环境的 Python 和 Node 22。没有模拟器时，执行 `node evals/operations_platforms/android-lab/transfer.mjs`，文件写入本机临时目录。上方带参数的命令仅在专用模拟器使用，将同一张测试图片写入其下载目录，随测试镜像一起清理。两种模式都通过隔离业务库和实际素材路由读取已授权原图，使用主进程的设备识别、传输和回执逻辑。

脚本先在两次独立确认中切换账号绑定、切换主题，再各自切回。两次旧确认均不能产生写入、文件核对或待处理登记。再次连接并明确确认后才写入测试图片。

脚本丢弃写入成功响应，重新打开本机登记文件，把同一序列号从模拟 USB 映射到模拟 Wi-Fi，要求看到原任务。核对上次传输和再次选图共检查两次文件，写入总数必须为一。撤销素材后禁止再次读取副本或写入。设备枚举、局域网发现、用户确认和断线由脚本模拟，不会建立真实网络配对。

### 原写入尚未结束时换线

先运行本机临时目录模式。第三条仅供装好教学场的专用 Android 模拟器使用。

```sh
node evals/operations_platforms/android-files.mjs
node evals/operations_platforms/android-lab/transfer.mjs --interrupted
node evals/operations_platforms/android-lab/transfer.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --interrupted
```

中断测试把 USB 写入停在创建目标目录之前，关闭原窗口连接。在同一主进程中，用另一个窗口经模拟 Wi-Fi 连接原手机。第一次检查时目录尚不存在，写入仍在途，必须保留待核对记录。随后原调用以断线结束。夹具依次准备独立空目录、临时文件和内容不符的图片，最后把测试目录移走。每次检查都重新打开本机登记文件核对状态、通道和配置隔离。五次检查都不再发起写入，只有最后一次可以按原目录不存在结束待核对状态。测试目录只在专用模拟器或本机临时目录中操作。

本地脚本另查临时文件和成品同时存在、目录为失效符号链接等情况。不能确认唯一普通文件时不得报告保存成功或误判目录不存在。

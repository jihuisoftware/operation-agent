# 营运收件 · Android 开发版

第 6 版支持预览电脑选择的待审核稿件并标记标题或正文的一处修改建议，也可向电脑分享小红书作品计数、公开评论线索或单条公开文章地址。应用不后台监听通知，不读剪贴板，不请求网络权限，不能登录平台、审核或发送回复。配套桌面开发版仍可使用第 1 至 5 版已有的收件功能。旧桌面包可能不识别第 6 版。

## 构建与操作

需要 JDK 17、Android SDK Platform 36、Build Tools 36.1.0、`zip` 和 `shasum`。设置 `JAVA_HOME` 和 `ANDROID_HOME` 后，在仓库根目录运行以下命令。

```sh
bash scripts/build/android-test-apk.sh share
```

最后一行包含摘要和 `share.apk` 的绝对路径。每次构建使用新的临时测试密钥，不能直接覆盖另一个密钥签出的安装。仅在自己的测试设备上使用。首次连接时选择与手机上安装的同一份可信 APK。校验的是基础安装包字节一致性，不证明 APK 的发布者身份。测试密钥不用于分发。

手机上可以直接打开「营运收件」填写编号，或将一条包含公开笔记长链接的纯文本通过 Android 系统分享给该应用。识别范围限定为 `https://www.xiaohongshu.com/explore/<编号>` 和 `https://www.xiaohongshu.com/discovery/item/<编号>`。应用只从唯一匹配的链接中提取笔记编号。不会跟随短链接、保存分享正文或读取查询参数。评论编号和收件账号 ID 由使用者核对后填写。没有评论编号时留空。不要输入密码或验证码。

「允许电脑读取本条线索」会冻结本次输入，最多开放 90 秒。已经获得系统调试权限的电脑可在此时读取这条记录。失焦、进入后台、超时或手动清空会停止共享。桌面在正式登记前核验已确认的应用、前台窗口、同一个分享事件、当前运营范围及网页登录观察。账号 ID 来自人工输入，不能证明手机上的第三方应用实际登录身份。参见[使用说明](../../docs/user-guide.md#接收手机公开评论线索开发版)。

## 预览电脑稿件

在第 5 或第 6 版中点「在手机预览电脑稿件」，再点「允许接收一次」。请保持应用在前台。90 秒内到电脑选择稿件，在系统确认框核对手机、主题、标题、版本和字节数。详见[使用指南](../../docs/user-guide.md#在手机上预览待审核稿件开发版)。

接收端只允许系统调试进程打开本次前台窗口的一次写入管道。手机核对完整性后显示标题和正文，90 秒后或失去焦点时清空。点「停止并清空」可提前退出。应用不把稿件写到文件、剪贴板、相册或其他应用。显示回执只带本次随机编号和内容摘要，不代表有人看过或同意发布。

调试授权本身权限较高，请只使用可信的手机和电脑。画面在清空前可能被旁观者或已授权的辅助服务看到。不要发送敏感内容。

## 标记稿件修改建议

第 6 版显示预览后，可轻点标题或正文某一行，选择「核对事实」「精简文字」或「调整语气」。检查位置后点「允许电脑接收这条建议」。每次预览只开放一条。已获调试权限的电脑可在预览有效期内读取随机编号、稿件摘要、位置和建议类型。不会回传所选文字，切到后台或预览到期后停止共享。

在原电脑点「接收手机修改建议」，确认后建议保存到原主题的稿件版本。清空手机预览不会撤回已登记的建议。电脑要求人工审核，不会自动改写和发布。详见[使用指南](../../docs/user-guide.md#从手机标记修改建议开发版)。

## 分享作品计数

支持 Android 系统分享的单条纯文本。长链接独占一行，作品编号为 24 位十六进制字符。仅支持小红书的 `explore`、`discovery/item` 和 `search_result` 详情链接。计数行只接受「点赞」「收藏」「评论」及精确非负整数，最多 15 位。采样时间可省略，提供时须精确到秒并带时区。合成示例如下。

```text
https://www.xiaohongshu.com/explore/aaaaaaaaaaaaaaaaaaaaaaaa
点赞 0 收藏 1,234 评论 31
采样时间 2026-12-19T09:00:00+08:00
```

手机只保留本次的编号、时间和计数。不打开链接，不接受多个链接、重复字段、缩写或额外正文作为计数。分享来源和时间未经第三方平台认证。请在手机上核对后点「允许电脑核对作品计数」，保持前台，90 秒内从电脑接收。收到文本超过 5 分钟或者两端时钟偏差超过 30 秒时需重新核对。

电脑在「运营平台 → 连接手机 → 接收手机作品计数」中点「核对本条计数」，通过本机 APK 核验后，再核对当前主题、原发布账号、作品和计数。只关联已有平台成功回执且能唯一定位的原帖。在发布记录里可以查看或撤回，不影响网页统计。手机接口 `/metrics` 和已有的 `/current`、`/article` 相互隔离。已获系统调试授权的电脑在共享期间可读取当前选定的记录。

## 分享公开文章

把单条 HTTPS 网址通过系统分享给「营运收件」，在手机上核对后点「允许电脑核对公开文章」。仅接受小写 ASCII 域名、默认端口和单段作品编号的公开详情路径，不能带账号、参数、片段或其他文字。可识别的前缀为 `article`、`post`、`item`、`note`、`story`、`docs` 和 `p`。

第 4 至 6 版也接受上述路径前的一层[语言目录](../../docs/user-guide.md#教助手搜索新网站开发版)。例如 `https://books.example/ja/post/coffee` 的路径类型是 `ja/post`。同编号的 `ko/post` 不会关联到这份资料。普通路径仍用 `a1`，带语言目录的用 `a2`。桌面同时核对协议、应用版本及当前验证过的完整路径类型。

电脑在单独的文章接口接收两个 SHA-256 摘要、路径类型与随机事件编号。评论接口不能读取这些字段。摘要可用于比对已知网址，仍应按敏感数据管理。应用不读取该网址指向的内容。桌面端另有应用核验和登记确认，详见[操作指南](../../docs/user-guide.md#从手机分享公开文章开发版)。

## 离线联测

复用[教学场的专用模拟器配置](../../evals/operations_platforms/android-lab/README.md#专用模拟器验收)。在单独的临时环境中准备 Android 11 AOSP ATD 和指定 ADB 端口，确认模拟器名称 `OPLessonATD`、序列号 `emulator-5676`、启动完成及项目测试环境的 `HERMES_PYTHON`。将 `APK` 指向本次的 `share.apk`。从仓库根目录使用 Node 22。

```sh
adb -P 17431 -s emulator-5676 install -t "$APK"
node evals/operations_platforms/android-lab/draft.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --feedback --body-mark --lose-response --expire
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$APK"
node evals/operations_platforms/write-attempts.mjs --chrome-metrics --phone-metrics "$ANDROID_HOME/platform-tools/adb" "$APK"
node evals/operations_platforms/article.mjs "$ANDROID_HOME/platform-tools/adb" "$APK" --localized
adb -P 17431 -s emulator-5676 emu kill
adb -P 17431 kill-server
```

四项脚本都核对 APK 摘要和目标模拟器，使用真实 Android Activity、内容提供程序、桌面手机会话、私有 HTTP 接口和隔离业务库。USB 枚举和确认弹窗为测试输入。不会连接真实平台。使用旧版 APK 复测普通文章时省略 `--localized`。使用第 4 至 6 版测试同一原文的多台设备分享、编号和独立撤回，见[双机联测](../../evals/operations_platforms/android-lab/README.md#同一窗口连接两台模拟器)。

评论演练在合成网页验证相反到达顺序，缺评论编号的第三条只进入人工列表。每条完整消息在 JSDOM 页面仅产生一次已批准的回复。计数演练使用离线 Chrome 和真实模拟器收件应用，网页 27 条评论、手机分享 31 条各自保留，重放、撤回、时间和失焦分别核对。文章演练还需要本机的 Chrome，会依次验证手机先分享和网页先保存。重复接收、带查询参数的地址和未允许读取的页面均不能增加记录。

系统接口依据 Android 的[接收用户分享内容](https://developer.android.com/develop/ui/compose/sharing/receive)和[内容提供程序权限](https://developer.android.com/guide/topics/providers/content-provider-creating)说明实现。分享入口与教学场使用不同的应用包和内容提供程序，教学场不能作为真实线索来源。

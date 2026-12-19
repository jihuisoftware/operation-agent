# 营运收件 · Android 开发版

这是可选的本地分享入口。配对、接管和预览可以独立使用。收件应用仅接收用户选中的一条小红书公开笔记线索，不后台监听系统通知，不读剪贴板，不请求网络权限。它没有登录平台、审核或发送回复的能力。

## 构建与操作

需要 JDK 17、Android SDK Platform 36、Build Tools 36.1.0、`zip` 和 `shasum`。设置 `JAVA_HOME` 和 `ANDROID_HOME` 后，在仓库根目录运行以下命令。

```sh
bash scripts/build/android-test-apk.sh share
```

最后一行包含摘要和 `share.apk` 的绝对路径。每次构建使用新的临时测试密钥，不能直接覆盖另一个密钥签出的安装。仅在自己的测试设备上使用。首次连接时选择与手机上安装的同一份可信 APK。校验的是基础安装包字节一致性，不证明 APK 的发布者身份。测试密钥不用于分发。

手机上可以直接打开「营运收件」填写编号，或将一条包含公开笔记长链接的纯文本通过 Android 系统分享给该应用。识别范围限定为 `https://www.xiaohongshu.com/explore/<编号>` 和 `https://www.xiaohongshu.com/discovery/item/<编号>`。应用只从唯一匹配的链接中提取笔记编号。不会跟随短链接、保存分享正文或读取查询参数。评论编号和收件账号 ID 由使用者核对后填写。没有评论编号时留空。不要输入密码或验证码。

「允许电脑读取本条线索」会冻结本次输入，最多开放 90 秒。已经获得系统调试权限的电脑可在此时读取这条记录。失焦、进入后台、超时或手动清空会停止共享。桌面在正式登记前核验已确认的应用、前台窗口、同一个分享事件、当前运营范围及网页登录观察。账号 ID 来自人工输入，不能证明手机上的第三方应用实际登录身份。参见[使用说明](../../docs/user-guide.md#接收手机公开评论线索开发版)。

## 离线联测

复用[教学场的专用模拟器配置](../../evals/operations_platforms/android-lab/README.md#专用模拟器验收)。在单独的临时环境中准备 Android 11 AOSP ATD 和指定 ADB 端口，确认模拟器名称 `OPLessonATD`、序列号 `emulator-5676`、启动完成及项目测试环境的 `HERMES_PYTHON`。将 `APK` 指向本次的 `share.apk`。从仓库根目录使用 Node 22。

```sh
adb -P 17431 -s emulator-5676 install -t "$APK"
node evals/operations_platforms/android-lab/inbox.mjs "$ANDROID_HOME/platform-tools/adb" "$APK"
adb -P 17431 -s emulator-5676 emu kill
adb -P 17431 kill-server
```

脚本核对 APK 摘要和目标模拟器，再向应用发送合成分享，填写虚构账号。手机先到与网页先到各生成一条消息、两个来源，缺评论编号的线索不入自动处理队列。测试使用真实 Android Activity、内容提供程序、桌面手机会话、私有 HTTP 接口和隔离业务库。模拟 USB 枚举、确认弹窗、网页登录观察、方案生成、人工审批和网页内容。实际运行收件解析、审批与提交许可逻辑，并只在 JSDOM 合成页面验证每条消息一次回复和结果回读。不会连接真实平台。

系统接口依据 Android 的[接收用户分享内容](https://developer.android.com/develop/ui/compose/sharing/receive)和[内容提供程序权限](https://developer.android.com/guide/topics/providers/content-provider-creating)说明实现。分享入口与教学场使用不同的应用包和内容提供程序，教学场不能作为真实线索来源。

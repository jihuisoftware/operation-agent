# 开发与 macOS 桌面打包

[返回产品首页](../README.md)

下面面向从源码运行、参与开发或打包应用的读者。已有应用包的用户可以直接阅读[使用指南](user-guide.md)。

### 本地开发

需要 macOS、Git 和 Xcode Command Line Tools。在仓库根目录运行；两个终端使用相同的数据目录。

**终端一：先停止已有后台服务，再启动。每次启动都按这个顺序执行。**

```bash
export HERMES_HOME="$HOME/hermes-operations-dev"
export HERMES_RUNTIME_DIR="$HERMES_HOME/tools"
source ./activate
./.hermes/bin/hermes gateway stop
./.hermes/bin/hermes gateway run -v
```

**终端二：启动桌面端。**

```bash
export HERMES_HOME="$HOME/hermes-operations-dev"
export HERMES_RUNTIME_DIR="$HERMES_HOME/tools"
source ./activate
npm ci # 首次运行或依赖变化时执行
HERMES_DESKTOP_HERMES_ROOT="$PWD" npm run dev --workspace apps/desktop
```

首次使用独立数据目录，需要重新配置模型提供方；其他配置空间的凭证不会自动继承。环境、连接、调试、Token 解析开关与完整命令见[产品与运行参考](../docs/operations-reference.md#本地开发)。

### 可选的 Nix 环境

Nix 配置仅面向 Apple Silicon macOS：`nix develop` 提供开发环境，`nix build .#desktop` 构建桌面包；也保留 Home Manager 的 macOS 安装与可选 launchd 服务。普通开发仍按上面的 PM 流程进行。

不再提供 messaging 包变体、旧终端聊天入口、Linux 构建目标、NixOS/systemd 或容器部署模块。终端工具、桌面 Gateway 与管理命令继续保留。

### 验证与构建

```bash
# 仓库阻断性静态检查
python scripts/check

# Desktop 类型与界面测试
npm run typecheck --workspace apps/desktop
npm run test:ui --workspace apps/desktop

# Python 测试统一使用仓库运行器
scripts/run_tests.sh tests/plugins/test_operations_debug.py -q

# 当前桌面构建的外壳测试包，不准备新的 Python 运行时，也不上传
npm run dist:mac --workspace apps/desktop -- --publish never
```

Python 测试需要独立测试环境。完整运行时安装包、签名、公证与发布准备见[构建指南](../apps/desktop/BUILDING.md)；详细命令见[发布命令](../docs/operations-reference.md#发布命令)。开发阶段不维护旧运营数据库兼容，升级前请核对数据格式说明。

### 跨平台测试包

在仓库根目录运行 [release.sh](../release.sh)。从干净的 Git 提交构建，版本取自 `pyproject.toml`。这些是测试包，正式分发前还需完成 Windows 签名、macOS 分发签名和公证。

| 命令 | 构建环境和产物 |
| --- | --- |
| `bash release.sh macos` | Apple Silicon 原生终端生成 arm64 轻量版 DMG 与 ZIP。 |
| `bash release.sh windows` | 在 Windows x64 用 Git Bash、Python 3.11+ x64 和 Inno Setup 6.3+ 生成轻量版 Compact-Setup.exe 与 MSIX。另见 [Windows 开发与测试包](windows-development.md)。 |
| `bash release.sh windows --full` | 生成包含可选工具和离线依赖缓存的 Windows 完整版。 |
| `bash release.sh all` 或 `bash release.sh` | 通过 GitHub Actions 构建两个平台，等待完成并下载产物。使用 `bash release.sh all --full` 可为 Windows 选择完整版。 |

本地构建输出到 `apps/desktop/release/`。本机与指定平台不匹配时也会使用 Actions，产物下载到 `apps/desktop/release/actions/<运行编号>/`。首次使用 Actions 时，先将工作流合入默认分支，推送待打包的提交，并用有 Actions 写权限的账号执行 `gh auth login`。

Mac 公开预览版由 `release.sh macos` 调用 `scripts/build-bundle.sh --variant bundled --compact`。它保留本地后台、运营所需依赖和内嵌网页，不附带离线重建缓存。单独的 `light` 变体只连接远端后台。签名发行、商店和更新渠道构建不使用 `--compact`。

### 运营预览版的安装身份

本机打包的 Electron 安装阶段与打包器共用 `.cache/desktop-inputs/packager/electron`。二者使用锁定版本的校验清单。重复构建可复用已校验的压缩包，其他依赖首次准备仍可能需要网络。构建过程不会使用个人目录中由 `electron_config_cache` 指定的归档。

轻量版构建后可用[运营数据升级与旧版回读演练](../evals/operations_platforms/README.md#运营数据升级与旧版回读)检查内嵌运行时，验证新旧插件交替打开普通业务数据后仍然保留未决动作和防重记录。该步骤与原生安装、签名、公证和应用内更新验收分开记录。

轻量提交构建通过构建器传入的 `OPERATIONS_DESKTOP_PREVIEW` 选择固定的应用身份，保留独立的后台启动器。只有 Apple Silicon 的运营轻量预览版启用 GitHub 版本检查和用户点击下载。完整包、开发构建和其他分发渠道继续沿用原来的更新策略。验证升级时使用临时配置目录，不要将开发环境凭证放进测试包。

`windows-check-v0.3.0` 这类标签只触发 Windows x64 构建和启动验收，产物留在 Actions。它不发布 GitHub Release，不能替代真实电脑上的安装、升级、卸载和平台登录验收。

### 本机交接安装包与开发增量

在仓库根目录使用已配置的项目环境运行 `python -m scripts.releases.local_preview`。命令从当前提交读取 [本地预览记录](local-preview/build.json)，按记录核对已经过签名和镜像检查的 DMG、ZIP 及包内两份构建标记。默认在 `apps/desktop/release/validation-构建提交前十位/` 查找文件。可用 `--inputs` 指定另一个已有目录，用 `--output` 指定尚不存在的输出目录。

生成的 `local-deliveries/handoff-交接提交前十位/` 位于构建清理范围之外。只有 `trial/` 可供本机试用，内含未公证的 Mac 安装包、说明和摘要。`development/` 含私有源码增量、交接说明、构建信息和独立摘要，只供有仓库权限的开发者使用。命令不会上传文件、创建标签或改变当前分支。接收端先核实来源和摘要，再按各自目录中的 README 操作。

增量范围为记录中基线之后至当前提交的全部提交，含中间历史。准备前请人工复核 `git log 基线..HEAD` 与涉及的文件，不要在交接分支提交凭据、个人资料或真实业务数据。工具在临时空仓库中仅预置基线，验证增量能独立还原到相同的提交和目录树。若构建后产品代码变化，需用新提交重打包并更新记录。重现旧交接时在独立工作树检出相应的交接提交。

### 创建安装包草稿与更新下载入口

[桌面工作流](../.github/workflows/desktop-installers.yml)默认仅保存构建产物。勾选 `draft` 才会把本次构建的 DMG、Windows 安装向导和校验文件上传到 GitHub Releases 草稿。ZIP 和 MSIX 仍可在 Actions 中获取。此流程不修改自动更新渠道。

1. 确定尚未使用的版本号，例如 `0.1.0`。核对 `pyproject.toml` 的 `project.version`，修改后用 `hermes pm lock` 同步 `uv.lock`，一并提交到默认分支。草稿使用该次提交和对应的 `v0.1.0` 标签名。已存在的远端标签不会被改写。
2. 在 [Actions → 构建桌面安装包](https://github.com/jihuisoftware/operation-agent/actions/workflows/desktop-installers.yml) 选择默认分支，留空 `commit`，选择 `macos`、`windows` 或 `all`，勾选 `draft`。首次仅准备 Mac 时选 `macos`。Windows 默认轻量版，勾选 `full` 改用完整版。也可用已登录的 GitHub CLI 执行以下命令。

   ```bash
   gh workflow run desktop-installers.yml --ref operation -f platform=macos -f draft=true
   ```

3. 到 [Releases](https://github.com/jihuisoftware/operation-agent/releases) 核对草稿中的提交、附件和清单。自动构建的是**未完成发行签名的测试包**。在同一提交完成下方的 Mac 签名与公证或 [Windows 验收](windows-development.md#尚未完成的发布门槛)，核对实际安装、首次启动与升级。Mac 本机签名构建需要先创建指向该提交的同名本地标签。不要直接将测试包当作正式包发布。
4. 用下面的命令重新整理验收后的附件。输入目录只放本次选定的原始文件，输出目录须为新目录。支持 Python 3.11+。示例为 Mac 单平台，双平台改为 `--platform all`，Windows 完整版另加 `--full`。

   ```bash
   python3 -m scripts.releases.desktop_downloads stage apps/desktop/release apps/desktop/release/public-0.1.0 --platform macos
   ```

5. 在草稿中移除测试附件，上传新目录内的全部文件，含配套的 `SHA256SUMS.txt`。每个文件必须小于 2 GiB。确认目标提交、系统要求、签名状态和已知问题后，人工发布。保留预览标记直到正式验收。若工作流上传中断，先检查现有草稿，避免重复创建。
6. **发布后**在仓库根目录同步首页。命令会匿名读取公开附件，核对 GitHub 记录的文件摘要和清单摘要，失败时保留原 README。检查差异后按项目流程提交 README。

   ```bash
   # 预览版或指定版本，链接固定到该标签
   python3 -m scripts.releases.desktop_downloads readme v0.1.0
   git diff -- README.md
   ```

正式版可省略标签，运行 `python3 -m scripts.releases.desktop_downloads readme` 使用 [GitHub 最新版直链](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases)。后续最新版需保持同名附件和相同的平台覆盖范围。若不同平台分批发布，使用指定标签并在更换版本时同步首页。首次公开前，首页的平台图标只链接到源码运行指南。

#### 单独发布未公证的 Mac 预览版

仅在维护者确认可以公开未公证包时，推送形如 `mac-preview-v0.1.0` 的新标签。**推送该标签会直接公开发行**，与上方手动运行的草稿流程相互独立。这个标签必须指向默认分支当前提交，版本须与该提交一致。工作流只构建 Apple Silicon 轻量版，检查磁盘映像、应用签名和隔离配置下的后台启动后，使用[未公证说明](mac-preview.md)发布 GitHub 预览版，不设为最新版。请勿把令牌、用户资料或开发环境文件放进构建输入。

构建失败且需要新提交时，保留原标签，改用带重试序号的标签（如 `mac-preview-v0.1.0-r2`）。公开后用实际发布标签运行 `python3 -m scripts.releases.desktop_downloads readme mac-preview-v0.1.0-r2` 生成带有未公证提示的固定链接。此模式不包含 Windows，不能用于正式版本。

#### 发布 Windows 轻量预览版并保留 Mac 下载

在 Windows x64 上从干净的目标提交运行 `bash release.sh windows`。通过启动检查后，按上文第 4 步使用 `--platform windows` 整理 EXE 和校验文件。把这两个文件上传到指向该提交的独立 GitHub 预览发行版，使用 `windows-preview-vX.Y.Z` 标签，明确说明签名状态。不要把未签名预览包设为正式最新版。

两个平台的版本可不同。公开后同时指定两个预览标签，脚本会分别校验安装包和各自的 `SHA256SUMS.txt`，再更新下载区。以后更新任一平台时，也请带上另一个平台的当前标签。

```bash
python -m scripts.releases.desktop_downloads readme mac-preview-v0.3.0 --windows-preview windows-preview-v0.4.0
```

### 打包并分发 macOS 应用

本仓库不再构建或发布 Hermes Docker 镜像及沙箱镜像。Docker 终端后端仍可使用已有镜像；桌面打包和更新无需 Docker Hub 凭证。

当前以 macOS 桌面应用为主，Windows x64 正在验证。终端聊天前端 `ui-tui`、`hermes --tui` / `--cli` 和“在终端中打开会话”已移除；完整包只装入桌面界面及共享后台。共享后端已统一到 `gateway/`：`rpc/` 处理辅助请求，`transport/` 负责通信，`contracts/` 定义协议，`runtime/` 提供共享运行环境；管理命令和非交互批处理保留。

共享会话存储集中在 [`state/`](../state/)：`store.py` 提供 `SessionDB`，其余模块负责消息、检索、用量、数据库迁移和恢复。Agent、Gateway 和管理命令共同使用这一层，测试位于 `tests/state/`。用户的 `state.db` 路径和内容不受源码目录调整影响；根目录 `hermes_state.py` 仅保留旧升级器需要的 `SessionDB` 兼容入口。

发给没有开发环境的用户，请选择带本地后台的 **`bundled` 包**：它同时包含 Electron 界面、Python 后台、锁定的依赖及托管工具，用户安装后不必再执行 `npm run dev`。模型服务仍需用户自行配置或登录。发行包不包含源码专属的“任务调试”页面，普通用户通过内容审核和排期操作。

**本机一键入口**

[打包脚本](../scripts/package_desktop.py)将本机架构、Python、Xcode、发行仓库和签名身份保存在 `.desktop-packaging/config.json`，并生成 `.desktop-packaging/package.sh`。整个本机目录以及 `.p12`、`.pfx`、`.p8` 文件均已加入 `.gitignore`；共享脚本保留在源码中，密码和私钥不写进配置。

首次在一台 Mac 上配置时，用 Python 3.11+ 执行一次；已配置的机器无需重复初始化：

```bash
python3 scripts/package_desktop.py init
```

以后在仓库根目录使用：

```bash
# 只检查环境、工作区和本机配置，不构建
.desktop-packaging/package.sh check

# 完整测试包：核对并提交源码改动后执行
.desktop-packaging/package.sh build
```

默认选择本机原生架构和 `bundled` 完整包，产物在 `apps/desktop/release/`。脚本不会自动提交、创建标签或上传发行安装包；构建会清理旧构建输出。Python 或 Xcode 路径变化时，更新本机配置及入口脚本。自动更新地址需另行配置，不能把打包成功当作更新服务已经可用。

正式签名需要先把含私钥的 **Developer ID Application** 证书导入登录钥匙串；只有 Apple Development 证书时无法完成分发签名。准备好证书后执行：

```bash
# 选择分发证书，并由Apple工具交互保存公证凭据到钥匙串
.desktop-packaging/package.sh setup-signing

# 先在源码中设置实际发行版本，并创建指向当前HEAD的同版本标签
# v0.1.0仅为示例；check不会创建标签或提交软件
.desktop-packaging/package.sh check --signed --tag v0.1.0
.desktop-packaging/package.sh build --signed --tag v0.1.0
```

签名模式会先核对证书、公证凭据、版本和标签，再调用现有完整构建器；构建后验证 `.app` 的签名、Gatekeeper 和公证票据。缺少凭据时停止，不会降级成未签名包。没有分发证书时，可以先使用普通 `build` 验证完整测试包；安装与更新仍按下文验收。

| 构建方式 | 适用场景 | 是否包含完整本地后台 |
| --- | --- | --- |
| `npm run dist:mac --workspace apps/desktop -- --publish never` | 开发时检查当前界面和打包外壳 | 不会重新准备运行时，不作为完整分发流程 |
| `scripts/build-bundle.sh` | 本机完整安装包测试 | 是，默认 `bundled`；本地脚本不做 Apple 公证 |
| `python3 scripts/bundles/desktop.py --tag vX.Y.Z --variant bundled` | 带签名、公证的版本构建 | 是；需先准备版本、证书和公证凭据 |
| `--variant light` | 连接已有远程后台的轻量客户端 | 否，不适合普通用户在本机运行运营任务 |

**1．准备构建环境与发行信息**

- 在 macOS 构建。当前支持 Apple Silicon 的 `arm64` 和 Intel 的 `x64`；应用配置的最低系统版本为 macOS 13。
- 安装 Git、可用的 **Python 3.11+** 和 Xcode 开发工具。完整构建器会准备锁定版本的 Python、Node、npm 等，不要求另行手工安装这些运行时依赖；签名、公证还需可用的 `codesign`、`notarytool` 和 `stapler`。
- 在对应架构的 Mac 或原生 CI runner 上分别构建、验收。当前完整构建器根据构建环境选择目标，不要直接加 `--x64` 或 `--arm64`，让 Electron 与 Python 运行时混用不同架构。
- 所有命令都在仓库根目录运行。构建打包已提交的 `HEAD`，**工作区必须干净，未提交修改不会作为发行内容**。

先检查工具：

```bash
git --version
python3 --version
xcode-select -p
xcrun --find clang

# 正式签名、公证还需通过下面两项
xcrun --find notarytool
xcrun --find stapler
```

如果系统 `python3` 低于 3.11，先切换到满足要求的 Python；本机测试脚本会尝试选择符合版本要求的 `python3` 或 `python`。

打包前核对以下文件。正式发行需确认版本、品牌与更新地址。完成源码修改后提交：

| 文件或设置 | 要确认的内容 |
| --- | --- |
| [pyproject.toml](../pyproject.toml) | 当前版本为 `0.0.0`；发行前改为实际版本，例如 `0.1.0`。稳定标签需与它一致，桌面产物版本由完整构建器注入 |
| [product-identity.cjs](../apps/desktop/product-identity.cjs) | 核对 `bundled` 的显示名称、应用标识和安装身份，并确认用户数据目录是否需要与上游版本隔离。当前完整包默认名仍为 **`Hermes Agent`**，修改开发环境的应用名不会自动改掉它 |
| [electron-builder.config.cjs](../apps/desktop/electron-builder.config.cjs) | 核对图标、协议、打包资源和更新配置；使用本项目自己的发行身份 |
| `GITHUB_REPOSITORY`、`CLOUDFLARE_R2_PUBLIC_URL` | 使用自己的发行仓库和更新服务，不能把运营版的更新交给上游 Hermes。完整更新管线另见下文 |
| 根目录 [LICENSE](../LICENSE) | 已恢复项目原始 MIT 许可证；发行时保留版权声明及第三方许可说明 |

不要把开发 Profile、数据库、API Key、网站登录数据或签名私钥提交进源码。安装后的用户数据保存在应用包外，不能把开发机的数据目录当作运行时载荷复制给用户。

**2．先生成完整的本机测试包**

```bash
# 此命令应无输出；先核对并提交需要打包的改动
git status --short

# 完整构建当前提交，不需要创建标签或推送代码
scripts/build-bundle.sh
```

产物位于 `apps/desktop/release/`，包括当前架构的 **DMG、ZIP 和应用目录**，具体名称以构建输出为准。DMG 供用户下载后安装，ZIP 也是后续更新管线需要的产物。

本地脚本会清理上一次构建输出、复用依赖缓存，并清除用于正式签名公证的环境变量。它生成的是验证完整运行时的测试包，**不是正式公证发行包**；即使系统钥匙串中的证书参与了部分二进制签名，也不能据此视为已完成公证。

**3．准备签名与公证，构建正式版本**

需要自己的 Apple Developer 账号，以及包含私钥的 **Developer ID Application** 证书。将导出的 `.p12` 放在源码仓库外；公证凭据可以使用钥匙串配置，或通过 CI 注入 App Store Connect API Key。Apple 的机制说明见[签名与公证文档](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)。

下面使用“`.p12` 签名证书＋钥匙串公证凭据”。`v0.1.0` 和证书路径均为示例，按实际发行版本替换。凭据初始化命令请逐条执行，完成交互提示后再继续：

```bash
# 交互式保存公证凭据到钥匙串；按提示输入账号、团队及应用专用密码
xcrun notarytool store-credentials "operations-notary"

export CSC_LINK="/absolute/path/DeveloperID.p12"

# 输入证书密码，输入不回显；不要把真实密码写进 README 或提交到仓库
read -r -s CSC_KEY_PASSWORD
export CSC_KEY_PASSWORD

export APPLE_NOTARY_PROFILE="operations-notary"
unset CSC_IDENTITY_AUTO_DISCOVERY
export GITHUB_REPOSITORY="your-org/your-repository"

# 先提交版本和发行配置，确认工作区干净；标签必须指向当前 HEAD
git status --short
git tag v0.1.0

# 直接调用完整构建器；不要用会清除签名凭据的 build-bundle.sh
python3 scripts/bundles/desktop.py --tag v0.1.0 --variant bundled --clean
```

也可以用 `APPLE_API_KEY`（`.p8` 文件路径）、`APPLE_API_KEY_ID`、`APPLE_API_ISSUER` 替代 `APPLE_NOTARY_PROFILE`。现有 CI 使用 Secret `APPLE_API_KEY_P8` 写出密钥文件，再交给公证钩子；CI 中直接注入签名变量，不执行上面的交互式 `read`。不要把密钥内容写入构建命令或项目文件。

完整构建会准备运行时并构建 Electron，签署应用及嵌套二进制，再由 [notarize.mjs](../apps/desktop/scripts/notarize.mjs) 提交 Apple 公证并将票据附加到 `.app`。**公证凭据未配置完整时，钩子可能跳过公证；仅出现“打包成功”不代表可以正式分发。** 应核对日志中的 `Accepted` 和票据附加结果。

构建器默认不会上传应用安装包或更新频道。公证会把待公证软件提交给 Apple；向用户分发或上传自己的发布站点是后续步骤。

**4．验证产物，再发给用户**

将下面路径替换成实际生成的 `.app` 路径。若改了产品名称，应用文件名也会变化：

```bash
RELEASE_APP="apps/desktop/release/mac-arm64/你的应用名.app"

codesign --verify --deep --strict --verbose=2 "$RELEASE_APP"
spctl --assess --type execute --verbose=4 "$RELEASE_APP"
xcrun stapler validate "$RELEASE_APP"
```

如果分发流程还需要给 **DMG 本身**附加公证票据，可以在生成最终 DMG 后执行：

```bash
RELEASE_DMG="apps/desktop/release/实际安装包名称.dmg"
xcrun notarytool submit "$RELEASE_DMG" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
xcrun stapler staple "$RELEASE_DMG"
xcrun stapler validate "$RELEASE_DMG"
```

ZIP 分发的是其中已经签名并附加票据的 `.app`，不要对 ZIP 执行 `stapler`。签名后不要修改包内源码、依赖或资源；改动后应重新构建、签名和验证。

在另一台同架构 Mac 或干净用户环境完成实际验收：

1. 退出开发版，停止旧后台，再安装并启动测试应用，避免旧开发环境掩盖运行时缺失。
2. 双击 DMG，将应用拖入「应用程序」，从 Finder 启动；无需打开终端、Vite 或手工运行 Python 后台。
3. 配置模型，验证聊天、资料读取、生成待审图文和登录状态持久化；发布验收另选明确授权的测试稿件。
4. 退出再打开应用，确认用户数据仍在，且没有连接到开发目录或依赖源码仓库。
5. 分别记录版本、提交 SHA、架构、签名身份及验收结果，再将对应 DMG 分发给用户。

**5．需要自动更新时，再接入发行管线**

自动更新还需要自有更新地址、匹配的 DMG/ZIP、更新清单以及真实的旧版→新版安装测试。只上传一个 DMG 不等于完成自动更新。

- 先核对 [.github/workflows/desktop-bundled-release.yml](../.github/workflows/desktop-bundled-release.yml)、[稳定版构建流程](../.github/workflows/stable-release.yml)和[稳定版发布流程](../.github/workflows/stable-release-publication.yml)中的仓库、存储地址、权限与 Secrets。
- 本项目已有 R2/更新频道管线；使用自己的 `CLOUDFLARE_R2_PUBLIC_URL`、存储桶和相关凭据，并按该流程发布产物与更新清单。仅设置 `GITHUB_REPOSITORY` 不代表 macOS 更新链路已经配置完成。
- 原生更新验收使用实际签名包，验证旧版安装、应用内更新、自动重新启动和用户数据保留，参见[安装与更新验收](../tests/install/BUNDLED_UPDATES.md)。
- `--commit` 构建适合独立试用，自动发行频道更新被关闭，应用身份带提交后缀；不要把它当成稳定版本的长期升级路线。

当前 README 描述的是构建与验收方法，不表示本运营分支已经产出通过全部分发验收的正式安装包。更细的准备/构建分离、缓存和版本规则见 [Desktop 构建指南](../apps/desktop/BUILDING.md)。

### 文档导航

| 文档 | 适合什么时候看 |
| --- | --- |
| [产品与运行参考](../docs/operations-reference.md) | 查功能细节、额度、执行边界、调试与完整启动命令 |
| [运营插件说明](../plugins/operations/README.md) | 查运营规则、数据保存、接口和恢复方式 |
| [功能代码导航](../docs/code-map.md) | 按功能定位实现与测试 |
| [研发评测入口](../evals/README.md) · [专项索引](../evals/CATALOG.md) | 能力/成本评测、运行条件与历史结果边界 |
| [开发工作流](../docs/development-workflow.md) · [任务交接目录](handoffs/) | 继续已有任务、核对改动与验证范围 |
| [Desktop 文档](../apps/desktop/README.md) · [构建指南](../apps/desktop/BUILDING.md) | 桌面连接、排错、打包与更新 |
| [开发约束](../AGENTS.md) · [贡献指南](../CONTRIBUTING.md) · [测试指南](../tests/AGENTS.md) | 开始修改代码前查阅 |

### 项目来源与许可证

基于 Nous Research 的 Hermes Agent，遵循 [MIT 许可证](../LICENSE)，元数据见 [pyproject.toml](../pyproject.toml)。独立技能与第三方依赖遵循各自的许可证。

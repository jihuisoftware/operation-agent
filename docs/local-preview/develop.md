# 营运智能体 · 开发交接

**本地预览 @VERSION@，共 @COMMITS@ 个增量提交。** 源码仅供项目成员本地使用。请勿把本目录当作安装包发送。

| 用途 | 完整提交 |
| --- | --- |
| 接收前必须已有的基线 | `@BASE@` |
| Mac 轻量包构建点 | `@BUILD@` |
| 本次源码与验收交接点 | `@HEAD@` |

## 在独立目录接收

需要 Git 和已有项目仓库。增量包不包含基线之前的历史。先通过可信的独立渠道核对交接点和文件摘要，再在本说明所在目录执行下列命令。请把仓库路径换成本机已有副本，任一步失败都应停止。

```bash
(
  set -eu
  handoff="$PWD"
  shasum -a 256 -c SHA256SUMS
  cd "/替换为本机路径/operation-agent"
  git cat-file -e '@BASE@^{commit}'
  git bundle verify "$handoff/operations.bundle"
  git fetch --no-tags "$handoff/operations.bundle" HEAD
  test "$(git rev-parse FETCH_HEAD)" = '@HEAD@'
  git worktree add --detach ../operations-preview-@VERSION@ '@HEAD@'
)
```

这组命令会写入本地 `FETCH_HEAD`，创建独立工作树，保留原分支和未提交改动。缺基线时，请先从已获授权的项目副本补齐基线。目标目录已存在时请另选新目录。进入新工作树后，在本地用 `git switch -c` 创建各自的开发分支。两位同事可分别负责以下方向。

| 方向 | 建议分支 | 入口与核对重点 |
| --- | --- | --- |
| 内容与资料 | `dev/local-writing` | `plugins/operations/writing_drafts.py`、`portable_writing.py`。同名跨主题、富文本、图序、引用及保存重试 |
| 存储与交付 | `dev/local-recovery` | `plugins/operations/portable.py`、`portable_files.py`。并发还原、同名文件保护、回滚和中断重试 |

## 本地核对

先读根目录及相关区域的 `AGENTS.md`、`docs/code-map.md` 和 `docs/architecture/06-v050-audit.md`。保持单一运营插件、业务与账号隔离和会话缓存前缀。不要复制日常配置或凭据。手机端冻结，保留现有费用和额度保护。小红书相关测试仍暂停，包括合成账号及混合套件。

在新工作树根目录执行。首次准备依赖需要网络，测试只使用临时资料。无需启动后台、登录或连接平台。若仓库只有浅层历史，旧版回退演练还需要对应历史提交和已校验的旧版应用，请在授权的项目环境中单独准备。

```bash
export HERMES_HOME="$(mktemp -d)"
export HERMES_RUNTIME_DIR="$HERMES_HOME/tools"
source ./activate
scripts/run_tests.sh tests/plugins/test_operations_restore_files.py tests/plugins/test_operations_portable_writing.py \
  tests/plugins/test_operations_portable_assets.py tests/plugins/test_operations_writing_images.py tests/plugins/test_operations_writing_conflicts.py \
  tests/plugins/test_operations_training_transfer.py tests/plugins/test_operations_training_evidence.py \
  tests/plugins/test_operations_training_copies.py tests/plugins/test_operations_writing_references.py tests/plugins/test_operations_writing_edits.py tests/scripts/test_local_preview.py tests/scripts/test_desktop_downloads.py
scripts/run-in-hermes-env python scripts/check --base @BASE@
```

桌面依赖准备、TypeScript 和构建见 `docs/desktop-development.md`。完整打包会清理该工作树的旧产物，请在独立副本操作。勿执行公开发布流程。另行启动后台前须在同一环境用 `./.hermes/bin/hermes gateway stop` 并等到结束。

## 验收边界与回退

- 本机已用 0.3.0 与 0.4.0 两套历史包内运行时完成升级、回退、再升级以及导入中断后的恢复。复核入口为 `evals/operations_platforms/local_workspace_upgrade.py`，详见同目录 README 的「本地工作草稿跨版本回读」。
- 复核真实草稿窗口可使用 `evals/operations_platforms/local_writing_window.py`，加 `--first-input` 可核对首次保存前的本机恢复。加 `--backup-drafts` 还会从窗口分别创建保存前后的备份，再用两个独立临时配置还原核对。加 `--draft-conflict` 还会用独立进程并发改稿并复核保留的两版。详见同目录 README 的「仅用本地草稿的 Mac 窗口演练」。这一步会启动临时网关和新旧应用，需独立的测试配置及图形会话。
- 在支持写作训练室的两份应用包之间运行 `evals/operations_platforms/local_training_upgrade.py`，复核关闭自动积累、关联资料回收、恢复和撤回批改。加 `--ordinary-edits` 改为检查普通稿件改回原文、暂停与恢复参考、采纳及还原偏好。单独加 `--transfer` 检查业务备份的依据重算、跨版本还原和二次迁移。单独加 `--references` 检查作品范文和评分在回收、还原资料后的状态，验证撤销后不再恢复参考。单独加 `--copies` 核对同文多次批改、撤销后重新计票和范文去重。旧包可能重复计算同一正文的不同副本。五组都只用本地合成记录，不需要配置模型。
- 网页回复只读核对可在项目测试环境中用 `scripts/run_tests.sh tests/plugins/test_operations_site_readback.py` 复核。`evals/operations_platforms/local_site_readback.py` 使用两个本地轻量包和临时业务，演练切换合成账号、原核对失效、回退领取新只读任务和回执重传。旧包不会拒绝所有过期核对结果。回退前请先结束正在进行的核对，结果不明时不要再次发送。
- 旧发行流程的 13 项失败已在本地离线回归中复核通过。含平台的窗口演练停在页面变化暂停检查，尚未完成后续回退。请保留未验范围和原有权限、签名检查。
- 用户本人盲评、真实账号、Windows 实机、Mac 公证和独立候选版 168 小时长测尚未完成。没有授权外发或调用付费模型。
- 源码回退请在独立目录检出所需提交。数据恢复必须单独处理，参阅 `docs/operations-business-transfer.md`。不得用旧客户端覆盖新配置或将结果不明的动作重新提交。

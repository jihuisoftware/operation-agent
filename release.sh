#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'HELP'
用法：bash release.sh [all|windows|macos] [--full]
  all      在 GitHub Actions 构建 Windows x64 和 macOS arm64（默认）
  windows  默认生成 Windows x64 轻量版 Setup.exe 和 MSIX，其他系统使用 Actions
  --full   构建含可选工具和离线依赖缓存的本机测试包，不用于公开预览
  macos    在 Apple Silicon 的原生终端构建 arm64 轻量版 DMG 和 ZIP，其他环境使用 Actions

本地构建需要干净的提交、Git、Python 3.11+ 和平台编译工具。Windows 使用 Git Bash 和 Inno Setup 6.3+。
Actions 构建需要已登录的 gh、已推送的当前提交，以及默认分支上的 desktop-installers.yml。
本地产物在 apps/desktop/release/；Actions 产物下载到 apps/desktop/release/actions/<运行编号>/。
HELP
}

fail() { printf '%s\n' "$*" >&2; exit 1; }

build_windows() {
  local iscc base version program
  local -a executables=() build_args=() installer_args=()
  iscc=$(command -v ISCC.exe || true)
  if [[ -z $iscc ]]; then
    for base in "$(printenv 'ProgramFiles(x86)' || true)" "${LOCALAPPDATA:-}/Programs"; do
      [[ -n $base ]] || continue
      iscc="$(cygpath -u "$base")/Inno Setup 6/ISCC.exe"
      [[ -f $iscc ]] && break
    done
  fi
  [[ -f $iscc ]] || fail '请安装 Inno Setup 6，或将 ISCC.exe 所在目录加入 PATH。'
  version=$(python -c 'from pathlib import Path; import sys; from scripts.releases.commit_build import version_at; print(version_at(Path.cwd(), sys.argv[1]))' "$commit")
  version=${version%$'\r'}
  local installer_name="Operations-Agent-$version-Windows-x64"
  if [[ $full == false ]]; then
    build_args+=(-Compact)
    installer_name+="-Compact"
    installer_args+=(/DCompact)
  fi
  printf '正在构建 %s\n' "$installer_name"
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build-bundle.ps1 "${build_args[@]}"
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows-desktop-smoke.ps1 -AppDirectory "$release_dir/win-unpacked"

  for program in "$release_dir"/win-unpacked/*.exe; do
    [[ -f $program ]] || continue
    case ${program##*/} in elevate.exe|Uninstall.exe) continue ;; esac
    executables+=("${program##*/}")
  done
  [[ ${#executables[@]} == 1 ]] || fail '无法从 win-unpacked 唯一识别桌面主程序。'
  # Deeply nested Python packages can exceed Inno Setup's source path limit.
  # Only the compiler needs the short path. Keep its mapping local to this step.
  (
    export MSYS2_ARG_CONV_EXCL='*'
    bundle=$(cygpath -aw "$release_dir/win-unpacked")
    for letter in {R..Z} {Q..D}; do
      drive="$letter:"
      if subst.exe "$drive" "$bundle" >/dev/null 2>&1; then
        trap 'subst.exe "$drive" /D || fail "无法解除临时盘符 $drive，请检查 subst 输出。"' EXIT
        trap 'exit 130' INT
        trap 'exit 143' TERM
        trap 'exit 129' HUP
        printf '使用临时盘符 %s 封装 %s\n' "$drive" "$bundle"
        # The installer template appends a backslash and wildcard to BundleDir.
        "$iscc" "${installer_args[@]}" "/DAppVersion=$version" "/DDesktopExe=${executables[0]}" \
          "/DBundleDir=$drive" "/F$installer_name-Setup" "/O$(cygpath -aw "$release_dir")" \
          "$(cygpath -aw scripts/operations-installer.iss)"
        exit 0
      fi
    done
    fail '无法为 win-unpacked 分配临时盘符，请检查是否有空闲盘符以及 subst.exe 是否可用。'
  )
  [[ -s "$release_dir/$installer_name-Setup.exe" ]] || fail '未找到生成的 Setup.exe。'
  printf 'Windows 安装包已生成：%s\n' "$PWD/$release_dir/$installer_name-Setup.exe"
}

build_on_actions() {
  local repository branch run destination origin
  command -v gh >/dev/null || fail '跨平台构建需要 GitHub CLI。请安装 gh 并执行 gh auth login。'
  origin=$(git remote get-url origin)
  case $origin in
    https://github.com/*) repository=${origin#https://github.com/} ;;
    git@github.com:*) repository=${origin#git@github.com:} ;;
    ssh://git@github.com/*) repository=${origin#ssh://git@github.com/} ;;
    *) fail '跨平台构建需要指向 GitHub.com 仓库的 origin。' ;;
  esac
  repository=${repository%.git}
  branch=$(gh repo view "$repository" --json defaultBranchRef --jq .defaultBranchRef.name)
  printf '为 %s 的提交 %s 请求构建 %s。\n' "$repository" "$commit" "$target"
  run=$(gh api -X POST "repos/$repository/actions/workflows/desktop-installers.yml/dispatches" \
    -H 'X-GitHub-Api-Version: 2026-03-10' -f "ref=$branch" -f "inputs[platform]=$target" \
    -f "inputs[commit]=$commit" -F "inputs[full]=$full" --jq .workflow_run_id)
  run=${run%$'\r'}
  [[ $run =~ ^[0-9]+$ ]] || fail 'GitHub 未返回运行编号，请在 Actions 中查看本次请求。'
  gh run watch "$run" --repo "$repository" --exit-status
  destination="$release_dir/actions/$run"
  gh run download "$run" --repo "$repository" --dir "$destination"
  printf '安装包已下载：%s\n' "$PWD/$destination"
}

target=${1-all}
full=false
if [[ $# == 2 && $2 == --full ]]; then
  full=true
elif [[ $# -gt 1 ]]; then
  usage >&2
  exit 2
fi
case $target in
  -h|--help) usage; exit 0 ;;
  all|windows|macos) ;;
  *) usage >&2; exit 2 ;;
esac
cd "$(dirname "${BASH_SOURCE[0]}")"
commit=$(git rev-parse HEAD)
changes=$(git status --porcelain --untracked-files=all)
[[ -z $changes ]] || fail "打包使用已提交的 HEAD，请先整理工作区：$changes"
release_dir=apps/desktop/release
case "$target:$(uname -s):$(uname -m)" in
  windows:MINGW*|windows:MSYS*|windows:CYGWIN*) build_windows ;;
  macos:Darwin:arm64)
    if [[ $full == true ]]; then
      bash scripts/build-bundle.sh --variant bundled
    else
      bash scripts/build-bundle.sh --variant bundled --compact
    fi ;;
  *) build_on_actions ;;
esac

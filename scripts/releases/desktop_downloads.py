"""Stage desktop installers and render links only for published, matching assets."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import urllib.request
from pathlib import Path

from scripts.bundles.release_artifacts import sha256_file, single
from scripts.releases.commit_build import output, version_at
from scripts.releases.versioning import version_from_tag

ROOT = Path(__file__).resolve().parents[2]
REPO = "jihuisoftware/operation-agent"
RELEASES = f"https://github.com/{REPO}/releases"
MAC = "Operations-Agent-macOS-arm64.dmg"
WIN = "Operations-Agent-Windows-x64-Setup.exe"
FULL = "Operations-Agent-Windows-x64-Full-Setup.exe"
SUMS = "SHA256SUMS.txt"
MAC_PREVIEW = "mac-preview-"
WIN_PREVIEW = "windows-preview-"
PREVIEWS = {
    MAC_PREVIEW: (MAC, "macos", "macOS · DMG", "未公证，可能被 macOS 拦截"),
    WIN_PREVIEW: (WIN, "windows", "Windows · EXE", "未签名，Windows 可能提示发布者未知"),
}
START = "<!-- desktop-downloads:start -->"
END = "<!-- desktop-downloads:end -->"


def manifest(digests: dict[str, str]) -> bytes:
    return "".join(f"{digests[name]}  {name}\n" for name in sorted(digests)).encode("ascii")


def stage(source: Path, destination: Path, version: str, platform: str, full: bool) -> None:
    if version == "0.0.0" or not version_from_tag(f"v{version}"):
        raise ValueError("请先设置有效的桌面发行版本")
    patterns = {}
    if platform in ("macos", "all"):
        patterns[MAC] = f"HermesBundled-{version}-mac-arm64.dmg"
    if platform in ("windows", "all"):
        variant = "" if full else "-Compact"
        patterns[FULL if full else WIN] = f"Operations-Agent-{version}-Windows-x64{variant}-Setup.exe"

    installers = {}
    for name, pattern in patterns.items():
        path = single(source.rglob(pattern))
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < 2**31:
            raise ValueError(f"需要非空且小于 2 GiB 的安装文件：{path}")
        installers[name] = path

    # Never include a prior build's assets or overwrite the original signed installer.
    destination.mkdir(parents=True, exist_ok=False)
    digests = {}
    for name, path in installers.items():
        asset = destination / name
        shutil.copyfile(path, asset)
        digests[name] = sha256_file(asset)
    (destination / SUMS).write_bytes(manifest(digests))


def installer_version(tag: str) -> str | None:
    for prefix in PREVIEWS:
        if tag.startswith(prefix):
            tag = re.sub(r"-r[1-9][0-9]*$", "", tag.removeprefix(prefix))
            break
    return version_from_tag(tag)


def verified_installers(release: dict, tag: str | None) -> set[str]:
    actual = release["tag_name"]
    wrong_version = actual != tag if tag else release["prerelease"]
    if not installer_version(actual) or wrong_version:
        raise ValueError("版本号不匹配")
    if release["draft"] or not release["published_at"]:
        raise ValueError("需要已公开的指定版本或最新正式版")

    assets = {}
    for asset in release["assets"]:
        name = asset["name"]
        if name not in (MAC, WIN, FULL, SUMS):
            continue
        digest = asset.get("digest") or ""
        if (name in assets or asset["state"] != "uploaded" or not 0 < asset["size"] < 2**31
                or asset["browser_download_url"] != f"{RELEASES}/download/{actual}/{name}"
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
            raise ValueError(f"附件尚未就绪或来源、摘要异常：{name}")
        assets[name] = digest.removeprefix("sha256:")

    # GitHub computes each asset digest. Reconstruct the exact manifest to catch
    # stale checksums after a maintainer replaces a test build with a signed one.
    expected = assets.pop(SUMS, None)
    if not assets or hashlib.sha256(manifest(assets)).hexdigest() != expected:
        raise ValueError("没有安装包或 SHA256SUMS.txt 与已发布附件不匹配")
    for prefix, (installer, *_) in PREVIEWS.items():
        if actual.startswith(prefix) and (not release["prerelease"] or set(assets) != {installer}):
            raise ValueError(f"{prefix} 预览版只能发布 {installer} 和校验文件")
    return set(assets)


def render_previews(releases: list[tuple[dict, str]]) -> str:
    buttons, details = [], []
    for release, tag in releases:
        verified_installers(release, tag)
        prefix = next(key for key in PREVIEWS if tag.startswith(key))
        asset, platform, title, warning = PREVIEWS[prefix]
        base = f"{RELEASES}/download/{tag}"
        size = next(item["size"] for item in release["assets"] if item["name"] == asset)
        buttons.append(f'  <a href="{base}/{asset}"><img src="docs/assets/readme/download-{platform}.svg" '
                       f'width="280" alt="下载 {title}"></a>')
        details.append(f'<a href="{base}/{asset}">{title}</a> · {tag.removeprefix(prefix)} · '
                       f'{size / 1_000_000:,.0f} MB · <a href="{base}/{SUMS}">SHA-256 校验</a> · {warning}')
    return "\n".join([
        '<p align="center"><strong>下载营运智能体 · 轻量预览版</strong></p>', "",
        '<p align="center">', *buttons, '</p>', "",
        '<p align="center">' + '<br>\n'.join(details) + '</p>', "",
        f'<p align="center"><a href="{RELEASES}">全部版本</a></p>',
    ])


def render_downloads(release: dict, tag: str | None) -> str:
    if tag and tag.startswith(tuple(PREVIEWS)):
        return render_previews([(release, tag)])
    names = verified_installers(release, tag)
    base = f"{RELEASES}/download/{tag}" if tag else f"{RELEASES}/latest/download"
    edition = "预览版 " + tag if tag and release["prerelease"] else tag or "最新正式版"
    buttons, links = [], []
    for platform, title, asset in (
        ("macos", "macOS · DMG", MAC),
        ("windows", "Windows · EXE" if WIN in names else "Windows 完整版 · EXE", WIN if WIN in names else FULL),
    ):
        if asset not in names:
            continue
        url = f"{base}/{asset}"
        buttons.append(f'  <a href="{url}"><img src="docs/assets/readme/download-{platform}.svg" '
                       f'width="280" alt="下载 {title}"></a>')
        links.append(f'<a href="{url}">{title}</a>')
    if WIN in names and FULL in names:
        links.append(f'<a href="{base}/{FULL}">Windows 完整版</a>')
    links.extend([f'<a href="{base}/{SUMS}">SHA-256 校验</a>', f'<a href="{RELEASES}">全部版本</a>'])
    return "\n".join([
        f'<p align="center"><strong>下载营运智能体 · {edition}</strong></p>', "",
        '<p align="center">', *buttons, '</p>', "",
        '<p align="center">' + " · ".join(links) + '</p>',
    ])


def public_release(tag: str | None) -> dict:
    # No token: the same release must be visible to anonymous readers.
    endpoint = f"tags/{tag}" if tag else "latest"
    with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/releases/{endpoint}", timeout=30) as response:
        return json.load(response)


def update_readme(path: Path, tag: str | None, *, windows_preview: str | None = None) -> None:
    if tag is not None and not installer_version(tag):
        raise ValueError("请指定 vX.Y.Z、mac-preview-vX.Y.Z 或 windows-preview-vX.Y.Z 标签")
    source = path.read_text(encoding="utf-8-sig")
    if source.count(START) != 1 or source.count(END) != 1 or source.index(START) > source.index(END):
        raise ValueError("README 下载区域标记异常")
    if windows_preview is not None:
        if not (tag and tag.startswith(MAC_PREVIEW) and windows_preview.startswith(WIN_PREVIEW)
                and installer_version(windows_preview)):
            raise ValueError("双平台预览需要指定 Mac 和 Windows 各自的预览标签")
        block = render_previews([(public_release(tag), tag), (public_release(windows_preview), windows_preview)])
    else:
        block = render_downloads(public_release(tag), tag)
    before, _, tail = source.partition(START)
    after = tail.partition(END)[2]
    result = f"{before}{START}\n{block}\n{END}{after}"
    if result != source:
        path.write_text(result, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("stage", help="准备公开下载附件和校验文件")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("destination", type=Path)
    prepare.add_argument("--platform", choices=("macos", "windows", "all"), required=True)
    prepare.add_argument("--full", action="store_true", help="使用 Windows 完整版")
    links = commands.add_parser("readme", help="从公开发行记录同步下载按钮")
    links.add_argument("tag", nargs="?", help="指定版本，省略时使用最新正式版")
    links.add_argument("--windows-preview", help="与 Mac 预览版并列展示的 Windows 轻量预览版标签")
    args = parser.parse_args()
    if args.command == "stage":
        version = version_at(ROOT, output(["git", "rev-parse", "HEAD"], ROOT))
        stage(args.source, args.destination, version, args.platform, args.full)
        print(f"v{version}")
    else:
        update_readme(ROOT / "README.md", args.tag, windows_preview=args.windows_preview)


if __name__ == "__main__":
    main()

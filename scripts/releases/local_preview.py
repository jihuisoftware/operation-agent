"""Prepare offline trial and developer folders from a reviewed local commit and pinned Mac artifacts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from scripts.bundles.release_artifacts import sha256_file
from scripts.releases.commit_build import require_commit, version_at
from scripts.releases.desktop_downloads import manifest

ROOT = Path(__file__).resolve().parents[2]
GUIDES = "docs/local-preview"
APP = "营运智能体.app/Contents/"
PAYLOAD = APP + "Resources/agent-payload/"


def _git(repo, *args):
    # In particular the empty receiving repository must not see the sender's
    # objects through a parent hook or an inherited GIT_DIR.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ALLOW_PROTOCOL="file", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1")
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, timeout=240,
                          encoding="utf-8", capture_output=True).stdout.strip()


def _record(repo, head):
    require_commit(head)
    if _git(repo, "rev-parse", "HEAD") != head:
        raise ValueError("工作副本的提交已变化，请重新确认交接范围")
    record = json.loads(_git(repo, "show", f"{head}:{GUIDES}/build.json"))
    base, build = (require_commit(record[key]) for key in ("base", "build"))
    for older, newer in ((base, build), (build, head)):
        _git(repo, "merge-base", "--is-ancestor", older, newer)
    if base == head or version_at(repo, build) != record["version"]:
        raise ValueError("构建版本或增量范围不匹配")
    # Only handoff material and verification code can postdate the packaged product.
    changed = _git(repo, "diff", "--name-only", build, head, "--", ".", ":(exclude)docs/**",
                   ":(exclude)tests/**", ":(exclude)evals/**", ":(exclude)README.md",
                   ":(exclude).gitignore", ":(exclude)scripts/releases/local_preview.py")
    if changed:
        raise ValueError("构建后产品代码已变化，请重新打包并更新交接记录")
    return record


def _check_archive(path, record):
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names) or any(name.startswith(PAYLOAD + "uv-cache/") for name in names):
            raise ValueError("轻量包包含重复文件或离线重建缓存")
        info = plistlib.loads(archive.read(APP + "Info.plist"))
        expected = {"CFBundleIdentifier": "com.jihuisoftware.operations.preview",
                    "CFBundleShortVersionString": record["version"], "LSMinimumSystemVersion": "13.0"}
        if not expected.items() <= info.items():
            raise ValueError("Mac 应用标识、版本或最低系统不匹配")
        payload = json.loads(archive.read(PAYLOAD + "manifest.json"))
        if payload.get("ref") != record["build"] or payload.get("target") != "darwin-arm64":
            raise ValueError("内嵌运行时的提交或架构不匹配")
        for prefix in (APP + "Resources/", PAYLOAD + "hermes-agent/"):
            stamp = json.loads(archive.read(prefix + "install-stamp.json"))
            expected = dict(source="commit-build", commit=record["build"], payload="bundled",
                            displayVersion=record["version"], baseVersion=record["version"], distribution="desktop-app")
            if not expected.items() <= stamp.items() or stamp.get("dirty") is not False:
                raise ValueError("客户端或后台的构建记录与干净提交不一致")
        tools = json.loads(archive.read(PAYLOAD + "tools/facts.json"))["packages"]
        if (not {"ffmpeg", "node", "python", "uv"} <= tools.keys()
                or {"chromium", "cua-driver", "llamacpp-metal", "llamacpp-cpu"}.intersection(tools)):
            raise ValueError("轻量包工具清单不匹配")


def _trial(inputs, record, folder):
    stem = f"Operations-Agent-{record['version']}-{record['build'][:10]}-local-arm64"
    for ext in ("zip", "dmg"):
        path = inputs / f"{stem}.{ext}"
        if path.is_symlink() or not path.is_file() or sha256_file(path) != record[ext]:
            raise ValueError(f"本地文件缺失或校验不符：{path.name}")
    _check_archive(inputs / (stem + ".zip"), record)
    dmg = folder / (stem + ".dmg")
    shutil.copyfile(inputs / dmg.name, dmg)
    if sha256_file(dmg) != record["dmg"]:
        raise ValueError("复制后的安装包校验失败")


def _source(repo, base, head, folder, reader):
    bundle = folder / "operations.bundle"
    _git(repo, "bundle", "create", str(bundle), f"^{base}", "HEAD")
    bundle.chmod(0o600)
    if _git(repo, "bundle", "list-heads", str(bundle)) != head + " HEAD":
        raise ValueError("增量包提交已变化或包含多余引用")

    # Prove that a recipient holding only the advertised base can apply the
    # bundle. No checkout, application startup or remote origin is involved.
    reader.mkdir()
    _git(reader, "init", "--bare", "-q")
    _git(reader, "fetch", "--quiet", "--no-tags", "--depth=1", str(repo), f"{base}:refs/heads/base")
    _git(reader, "bundle", "verify", str(bundle))
    _git(reader, "fetch", "--quiet", "--no-tags", str(bundle), "HEAD:refs/heads/incoming")
    if (_git(reader, "rev-parse", "incoming") != head or
            _git(reader, "rev-parse", "incoming^{tree}") != _git(repo, "rev-parse", head + "^{tree}")):
        raise ValueError("接收仓库还原结果与交接提交不一致")
    _git(reader, "fsck", "--connectivity-only", "--no-dangling")


def _finish(folder, text):
    (folder / "README.md").write_text(text + "\n", encoding="utf-8")
    hashes = {path.name: sha256_file(path) for path in folder.iterdir()}
    (folder / "SHA256SUMS").write_bytes(manifest(hashes))


def prepare(repo: Path, head: str, inputs: Path, output: Path):
    repo = repo.resolve()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"交接目录已存在：{output}")
    record = _record(repo, head)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        stage = Path(temporary).resolve()
        result = stage / "result"
        trial, dev = result / "trial", result / "development"
        result.mkdir(mode=0o700)
        trial.mkdir()
        dev.mkdir(mode=0o700)
        _trial(inputs, record, trial)
        _source(repo, record["base"], head, dev, stage / "reader")
        info = dict(record, head=head, commits=int(_git(repo, "rev-list", "--count", record["base"] + ".." + head)))
        (dev / "handoff.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        for folder, guide in ((trial, "install"), (dev, "develop")):
            text = _git(repo, "show", f"{head}:{GUIDES}/{guide}.md")
            for key, value in info.items():
                text = text.replace("@" + key.upper() + "@", str(value))
            _finish(folder, text)
        result.rename(output)
    return info


def main():
    parser = argparse.ArgumentParser(description="生成只保存在本机的试用和开发交接目录")
    parser.add_argument("--inputs", type=Path, help="包含原始 DMG 和 ZIP 的本地校验目录")
    parser.add_argument("--output", type=Path, help="尚不存在的目标目录")
    args = parser.parse_args()
    try:
        head = _git(ROOT, "rev-parse", "HEAD")
        release = ROOT / "apps/desktop/release"
        inputs = args.inputs or release / ("validation-" + _record(ROOT, head)["build"][:10])
        output = args.output or ROOT / "local-deliveries" / ("handoff-" + head[:10])
        result = prepare(ROOT, head, inputs, output)
    except (OSError, KeyError, ValueError, BadZipFile, plistlib.InvalidFileException, subprocess.SubprocessError) as exc:
        parser.exit(1, f"交接校验未通过：{exc}\n")
    print(f"已核对本地安装包和 {result['commits']} 个增量提交，交接目录为 {output}")


if __name__ == "__main__":
    main()

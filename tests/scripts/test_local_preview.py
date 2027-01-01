"""Build local-only handoffs against small real Git histories and release archives."""
import hashlib
import json
import plistlib
import subprocess
from zipfile import ZipFile

import pytest

from scripts.releases import local_preview as handoff


def git(root, *args):
    return subprocess.check_output(["git", "-c", "user.name=Local", "-c", "user.email=local@example.invalid",
                                    "-c", "commit.gpgsign=false", *args], cwd=root, text=True, timeout=15).strip()


def commit(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(root, "add", name)
    git(root, "commit", "-qm", name)
    return git(root, "rev-parse", "HEAD")


def archive(path, build, *, dirty=False, inner=None):
    prefix = "营运智能体.app/Contents/"
    payload = prefix + "Resources/agent-payload/"
    stamp = dict(source="commit-build", commit=build, displayVersion="0.5.0", baseVersion="0.5.0",
                 dirty=dirty, payload="bundled", distribution="desktop-app")
    with ZipFile(path, "w") as package:
        package.writestr(prefix + "Info.plist", plistlib.dumps(dict(
            CFBundleIdentifier="com.jihuisoftware.operations.preview", CFBundleShortVersionString="0.5.0",
            LSMinimumSystemVersion="13.0")))
        package.writestr(prefix + "Resources/install-stamp.json", json.dumps(stamp))
        package.writestr(payload + "hermes-agent/install-stamp.json", json.dumps(dict(stamp, commit=inner or build)))
        package.writestr(payload + "manifest.json", json.dumps(dict(ref=build, target="darwin-arm64")))
        package.writestr(payload + "tools/facts.json", json.dumps(dict(
            packages={name: {} for name in ("ffmpeg", "uv", "python", "node")})))


@pytest.fixture
def release(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init", "-q")
    base = commit(repo, "pyproject.toml", '[project]\nversion = "0.4.0"\n')
    build = commit(repo, "pyproject.toml", '[project]\nversion = "0.5.0"\n')
    artifacts = tmp_path / "inputs"
    artifacts.mkdir()
    stem = "Operations-Agent-0.5.0-" + build[:10] + "-local-arm64"
    dmg = artifacts / (stem + ".dmg")
    zip_path = artifacts / (stem + ".zip")
    dmg.write_bytes(b"local installer bytes")
    archive(zip_path, build)
    record = dict(base=base, version="0.5.0", build=build, dmg=handoff.sha256_file(dmg), zip=handoff.sha256_file(zip_path))
    commit(repo, "docs/local-preview/install.md", "本地安装与回退")
    commit(repo, "docs/local-preview/develop.md", "独立工作区")
    commit(repo, "docs/local-preview/build.json", json.dumps(record))
    return repo, artifacts, record


def test_offline_transfer_recreates_the_exact_commits_without_untracked_files(release, tmp_path):
    repo, inputs, record = release
    head = git(repo, "rev-parse", "HEAD")
    (repo / "untracked.txt").write_text("private", encoding="utf-8")
    (inputs / "other.txt").write_text("not part of the release", encoding="utf-8")
    output = tmp_path / "team"
    handoff.prepare(repo, head, inputs, output)
    trial, dev = output / "trial", output / "development"
    assert {p.name for p in output.iterdir()} == {"trial", "development"}
    assert {p.name for p in trial.iterdir()} == {next(inputs.glob("*.dmg")).name, "README.md", "SHA256SUMS"}
    for folder in (trial, dev):
        checks = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
        assert len(checks) == len(list(folder.iterdir())) - 1
        for row in checks:
            digest, name = row.split("  ")
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    bundle = dev / "operations.bundle"
    assert git(repo, "bundle", "list-heads", str(bundle)) == head + " HEAD"
    empty = tmp_path / "reader"
    empty.mkdir()
    git(empty, "init", "-q")
    with pytest.raises(subprocess.CalledProcessError):
        git(empty, "bundle", "verify", str(bundle))
    git(empty, "fetch", "--depth=1", "--no-tags", str(repo), record["base"])
    git(empty, "fetch", "--no-tags", str(bundle), "HEAD")
    assert git(empty, "rev-parse", "FETCH_HEAD") == head
    assert git(empty, "rev-parse", "FETCH_HEAD^{tree}") == git(repo, "rev-parse", "HEAD^{tree}")
    assert git(repo, "rev-parse", "HEAD") == head
    received = tmp_path / "received"
    git(empty, "worktree", "add", "--detach", str(received), head)
    assert git(received, "status", "--porcelain") == ""
    assert git(received, "rev-parse", "HEAD") == head
    assert not (received / "untracked.txt").exists()
    with pytest.raises(FileExistsError):
        handoff.prepare(repo, head, inputs, output)


@pytest.mark.parametrize("issue", ["wrong-commit", "dirty", "changed-source", "tampered-dmg", "extra-ref"])
def test_mismatched_release_never_publishes_a_partial_directory(release, tmp_path, issue):
    repo, inputs, record = release
    if issue in ("wrong-commit", "dirty"):
        path, = inputs.glob("*.zip")
        archive(path, record["build"], dirty=issue == "dirty", inner=record["base"] if issue == "wrong-commit" else None)
        record["zip"] = handoff.sha256_file(path)
        commit(repo, "docs/local-preview/build.json", json.dumps(record))
    elif issue == "changed-source":
        commit(repo, "plugins/operations/writer.py", "new = True")
    elif issue == "tampered-dmg":
        next(inputs.glob("*.dmg")).write_bytes(b"unexpected bytes")
    else:
        record["base"] = record["build"] + " --all"
        commit(repo, "docs/local-preview/build.json", json.dumps(record))
    output = tmp_path / "team"
    with pytest.raises(ValueError):
        handoff.prepare(repo, git(repo, "rev-parse", "HEAD"), inputs, output)
    assert not output.exists()

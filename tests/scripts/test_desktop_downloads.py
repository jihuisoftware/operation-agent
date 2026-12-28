"""Exercise the installer hand-off from build output to public download links."""
import hashlib
import io
import json

import pytest

from scripts.releases import desktop_downloads as downloads


def public_release(directory, tag="v0.1.0"):
    assets = []
    for path in directory.iterdir():
        content = path.read_bytes()
        assets.append({
            "name": path.name,
            "size": len(content),
            "state": "uploaded",
            "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
            "browser_download_url": f"{downloads.RELEASES}/download/{tag}/{path.name}",
        })
    return {"tag_name": tag, "draft": False, "prerelease": True,
            "published_at": "2026-12-19T00:00:00Z", "assets": assets}


def test_stage_picks_exact_version_and_variant_and_checks_final_bytes(tmp_path):
    source = tmp_path / "builds"
    source.mkdir()
    (source / "HermesBundled-0.1.0-mac-arm64.dmg").write_bytes(b"mac")
    (source / "Operations-Agent-0.1.0-Windows-x64-Compact-Setup.exe").write_bytes(b"compact")
    (source / "Operations-Agent-0.1.0-Windows-x64-Setup.exe").write_bytes(b"full")
    (source / "unrelated.zip").write_bytes(b"private")
    dest = tmp_path / "public"
    with pytest.raises(ValueError):
        downloads.stage(source, dest, "0.2.0", "all", False)
    downloads.stage(source, dest, "0.1.0", "all", False)
    assert {file.name for file in dest.iterdir()} == {downloads.MAC, downloads.WIN, downloads.SUMS}
    assert (dest / downloads.WIN).read_bytes() == b"compact"
    assert (dest / downloads.SUMS).read_bytes() == (
        f"{hashlib.sha256(b'compact').hexdigest()}  {downloads.WIN}\n"
        f"{hashlib.sha256(b'mac').hexdigest()}  {downloads.MAC}\n"
    ).encode()
    downloads.stage(source, tmp_path / "full", "0.1.0", "windows", True)
    assert (tmp_path / "full" / downloads.FULL).read_bytes() == b"full"
    (dest / downloads.WIN).write_bytes(b"signed")
    with pytest.raises(ValueError, match="SHA256SUMS"):
        downloads.render_downloads(public_release(dest), "v0.1.0")


def test_public_links_only_for_verified_platforms_and_stable_latest(tmp_path, monkeypatch):
    (tmp_path / "HermesBundled-0.1.0-mac-arm64.dmg").write_bytes(b"mac")
    downloads.stage(tmp_path, tmp_path / "assets", "0.1.0", "macos", False)
    release = public_release(tmp_path / "assets")
    readme = tmp_path / "README.md"
    initial = f"before\n{downloads.START}\npending\n{downloads.END}\nafter\n"
    readme.write_text(initial)
    urls = []

    def fetch(url, timeout):
        urls.append(url)
        return io.BytesIO(json.dumps(release).encode())

    monkeypatch.setattr(downloads.urllib.request, "urlopen", fetch)
    release["draft"] = True
    with pytest.raises(ValueError):
        downloads.update_readme(readme, "v0.1.0")
    release["draft"] = False
    with pytest.raises(ValueError):
        downloads.update_readme(readme, None)
    with pytest.raises(ValueError):
        downloads.update_readme(readme, "v0.2.0")
    assert readme.read_text() == initial

    downloads.update_readme(readme, "v0.1.0")
    assert urls[-1].endswith("/releases/tags/v0.1.0")
    preview = readme.read_text()
    assert f"/download/v0.1.0/{downloads.MAC}" in preview and "windows" not in preview.lower()
    assert preview.startswith("before\n") and preview.endswith("\nafter\n")
    downloads.update_readme(readme, "v0.1.0")
    assert readme.read_text() == preview
    release["prerelease"] = False
    downloads.update_readme(readme, None)
    assert urls[-1].endswith("/releases/latest")
    assert f"/latest/download/{downloads.MAC}" in readme.read_text()


@pytest.mark.parametrize("tag", ["mac-preview-v0.1.1", "mac-preview-v0.1.1-r2"])
def test_unnotarized_mac_preview_is_pinned_and_never_eligible_for_latest(tmp_path, tag):
    (tmp_path / "HermesBundled-0.1.1-mac-arm64.dmg").write_bytes(b"x" * 1_600_000)
    downloads.stage(tmp_path, tmp_path / "assets", "0.1.1", "macos", False)
    release = public_release(tmp_path / "assets", tag)
    links = downloads.render_downloads(release, tag)
    assert "未公证" in links and f"/download/{tag}/{downloads.MAC}" in links
    assert "轻量" in links and "2 MB" in links
    assert "download-windows.svg" not in links
    release["prerelease"] = False
    with pytest.raises(ValueError):
        downloads.render_downloads(release, None)


def test_two_platform_previews_keep_independent_versions_and_checksums(tmp_path, monkeypatch):
    mac, windows = "mac-preview-v0.3.0", "windows-preview-v0.4.0"
    (tmp_path / "HermesBundled-0.3.0-mac-arm64.dmg").write_bytes(b"mac")
    (tmp_path / "Operations-Agent-0.4.0-Windows-x64-Compact-Setup.exe").write_bytes(b"windows")
    downloads.stage(tmp_path, tmp_path / "mac", "0.3.0", "macos", False)
    downloads.stage(tmp_path, tmp_path / "win", "0.4.0", "windows", False)
    releases = {mac: public_release(tmp_path / "mac", mac), windows: public_release(tmp_path / "win", windows)}

    def fetch(url, timeout):
        return io.BytesIO(json.dumps(releases[url.rsplit("/", 1)[1]]).encode())

    monkeypatch.setattr(downloads.urllib.request, "urlopen", fetch)
    readme = tmp_path / "README.md"
    readme.write_text(f"{downloads.START}\npending\n{downloads.END}\n", encoding="utf-8")
    downloads.update_readme(readme, mac, windows_preview=windows)
    published = readme.read_text(encoding="utf-8")
    for tag, asset in ((mac, downloads.MAC), (windows, downloads.WIN)):
        assert f"/download/{tag}/{asset}" in published
        assert f"/download/{tag}/{downloads.SUMS}" in published
    assert "未签名" in published and "未公证" in published
    assert "Windows 验证中" not in published
    releases[windows]["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="SHA256SUMS"):
        downloads.update_readme(readme, mac, windows_preview=windows)
    assert readme.read_text(encoding="utf-8") == published


def test_windows_preview_requires_an_explicit_prerelease_with_only_the_compact_exe(tmp_path):
    tag = "windows-preview-v0.4.0-r2"
    (tmp_path / "Operations-Agent-0.4.0-Windows-x64-Compact-Setup.exe").write_bytes(b"exe")
    downloads.stage(tmp_path, tmp_path / "win", "0.4.0", "windows", False)
    release = public_release(tmp_path / "win", tag)
    assert "download-windows.svg" in downloads.render_downloads(release, tag)
    release["prerelease"] = False
    with pytest.raises(ValueError):
        downloads.render_downloads(release, None)
    (tmp_path / "HermesBundled-0.4.0-mac-arm64.dmg").write_bytes(b"mac")
    downloads.stage(tmp_path, tmp_path / "both", "0.4.0", "all", False)
    with pytest.raises(ValueError):
        downloads.render_downloads(public_release(tmp_path / "both", tag), tag)

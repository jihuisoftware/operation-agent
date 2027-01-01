"""Local media and topic files survive failed business imports without replacing user files."""
from contextlib import closing
import errno
from io import BytesIO
from pathlib import Path
import sqlite3
import subprocess
import sys
from zipfile import ZipFile

from PIL import Image
import pytest

from plugins.operations import folder_files, portable, source_media
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def transfer(tmp_path, monkeypatch):
    home = tmp_path / "source"
    home.mkdir()
    (home / "config.yaml").write_text("{}")
    monkeypatch.setenv("HERMES_HOME", str(home))
    source = Workspaces()
    store = source.store()
    business = store.scope["business_id"]
    source.create("工作记录", business=business)
    for color in ("blue", "orange"):
        stream = BytesIO()
        Image.new("RGB", (10, 10), color).save(stream, "PNG")
        raw = stream.getvalue()
        store.add_asset(color + ".png", raw, True)
        if color == "blue":
            source_media.save_payload(store, raw, "image/png")
    archive = tmp_path / "local.zip"
    portable.export_business(source, business, archive)
    with ZipFile(archive) as z:
        names = list(portable.inspect(z)["files"])
        files = {name: z.read(name) for name in names}
    assert len(files) == 3
    target = Workspaces(tmp_path / "destination")
    return archive, target, business, files


def test_conflict_in_last_file_leaves_no_partial_media_and_never_overwrites(transfer):
    archive, target, business, files = transfer
    before = target.catalog()
    *good, last = files
    existing = target.root / last
    existing.parent.mkdir(exist_ok=True)
    existing.write_bytes(b"user-file")
    with pytest.raises(ValueError, match="素材"):
        portable.restore(target, archive)
    assert existing.read_bytes() == b"user-file" and before == target.catalog()
    assert not any((target.root / name).exists() for name in good)
    existing.rename(target.root / "original-user-file")
    assert portable.restore(target, archive)["business"] == business
    assert all((target.root / name).read_bytes() == raw for name, raw in files.items())


def test_error_after_link_releases_new_topic_files_and_preserves_shared_assets(transfer, monkeypatch):
    archive, target, business, files = transfer
    shared = next(iter(files))
    existing = target.root / shared
    existing.parent.mkdir(exist_ok=True)
    existing.write_bytes(files[shared])
    original = existing.stat()
    before = target.catalog()
    paths = set((target.root / "topics").glob("*.db"))
    publish = portable.publish_exclusive

    def cut(source, dest):
        publish(source, dest)
        if dest.suffix == ".db":
            raise OSError("interrupted after link")

    with monkeypatch.context() as patch:
        patch.setattr(portable, "publish_exclusive", cut)
        with pytest.raises(OSError, match="after link"):
            portable.restore(target, archive)
    assert before == target.catalog()
    assert set((target.root / "topics").glob("*.db")) == paths
    assert existing.stat().st_ino == original.st_ino and existing.read_bytes() == files[shared]
    assert portable.restore(target, archive)["business"] == business


def test_failed_exclusive_copy_is_retryable_on_volumes_without_hard_links(transfer, monkeypatch):
    import shutil

    archive, target, business, files = transfer

    def no_links(*_):
        raise OSError(errno.ENOTSUP, "links unavailable")

    original = shutil.copyfileobj

    def cut(source, dest, *args, **kwargs):
        if Path(dest.name).parent == target.root / "assets":
            dest.write(source.read(5))
            raise OSError("interrupted media copy")
        original(source, dest, *args, **kwargs)

    before = target.catalog()
    with monkeypatch.context() as patch:
        patch.setattr(folder_files.os, "link", no_links)
        patch.setattr(shutil, "copyfileobj", cut)
        with pytest.raises(OSError, match="interrupted media copy"):
            portable.restore(target, archive)
        assert before == target.catalog()
        patch.setattr(shutil, "copyfileobj", original)
        assert portable.restore(target, archive)["business"] == business
    assert all((target.root / name).read_bytes() == raw for name, raw in files.items())
    with closing(sqlite3.connect(target.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


INTERRUPT = """
import errno, os, shutil, sys
from pathlib import Path
from plugins.operations import portable
from plugins.operations.workspaces import Workspaces

archive, destination, mode = sys.argv[1:]
directory = Workspaces(Path(destination))
publish = portable.publish_exclusive
copy = shutil.copyfileobj

def interrupt(source, target):
    publish(source, target)
    if target.parent == directory.root / mode:
        os._exit(73)

def no_links(*args):
    raise OSError(errno.ENOTSUP, "no links")

def partial(source, target, *args, **kwargs):
    if Path(target.name).parent == directory.root / "assets":
        target.write(source.read(7))
        target.flush()
        os._exit(73)
    return copy(source, target, *args, **kwargs)

if mode == "partial":
    os.link = no_links
    shutil.copyfileobj = partial
else:
    portable.publish_exclusive = interrupt
portable.restore(directory, archive)
"""


def crash(archive, target, mode):
    result = subprocess.run([sys.executable, "-B", "-c", INTERRUPT, str(archive), str(target.root), mode],
                            cwd=Path(__file__).resolve().parents[2], timeout=30, check=False)
    assert result.returncode == 73


@pytest.mark.parametrize("mode", ["topics", "assets", "partial"])
def test_process_exit_before_commit_and_retry_leave_only_the_registered_files(transfer, mode):
    archive, target, business, files = transfer
    before = target.catalog()
    scratch = target.root / "topics"
    original_files = set(scratch.glob("*.db"))
    crash(archive, target, mode)
    reopened = Workspaces(target.root)
    assert reopened.catalog() == before
    assert set(scratch.glob("*.db")) - original_files
    assert portable.restore(reopened, archive)["business"] == business
    with reopened.connection() as db:
        registered = {target.root / row[0] for row in db.execute("SELECT file FROM topics WHERE business_id=?", (business,))}
    assert len(registered) == 2
    assert set(scratch.glob("*.db")) == original_files | registered
    assert not list(target.root.glob(".operations-restore-*"))
    assert all((target.root / name).read_bytes() == raw for name, raw in files.items())


def test_restart_does_not_remove_a_file_that_replaced_an_unregistered_link(transfer):
    archive, target, business, _ = transfer
    before = set((target.root / "topics").glob("*.db"))
    crash(archive, target, "topics")
    orphan, = set((target.root / "topics").glob("*.db")) - before
    replacement = target.root / "replacement"
    replacement.write_bytes(b"new owner")
    replacement.replace(orphan)
    assert portable.restore(target, archive)["business"] == business
    assert orphan.read_bytes() == b"new owner"


def test_an_external_replacement_of_a_partial_copy_is_never_deleted(transfer):
    archive, target, _, files = transfer
    crash(archive, target, "partial")
    partial, = [target.root / name for name in files if (target.root / name).exists()]
    replacement = target.root / "changed"
    replacement.write_bytes(partial.read_bytes())
    replacement.replace(partial)
    with pytest.raises(ValueError, match="已有素材"):
        portable.restore(target, archive)
    assert partial.read_bytes() == files[partial.relative_to(target.root).as_posix()][:7]


def test_rollback_preserves_edits_to_a_newly_installed_asset(transfer, monkeypatch):
    archive, target, _, _ = transfer
    original = portable.publish_exclusive
    edited = []

    def change(source, dest):
        result = original(source, dest)
        if dest.parent.name == "assets":
            dest.write_bytes(b"updated elsewhere")
            edited.append(dest)
            raise OSError("external change")
        return result

    before = target.catalog()
    monkeypatch.setattr(portable, "publish_exclusive", change)
    with pytest.raises(OSError, match="external change"):
        portable.restore(target, archive)
    assert target.catalog() == before
    assert edited[0].read_bytes() == b"updated elsewhere"


def test_existing_media_edited_after_preflight_aborts_both_topics(transfer, monkeypatch):
    archive, target, _, files = transfer
    name, raw = next(iter(files.items()))
    path = target.root / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(raw)
    before = target.catalog()
    paths = set((target.root / "topics").glob("*.db"))
    install = portable.install

    def change(*args):
        path.write_bytes(raw[::-1])
        return install(*args)

    monkeypatch.setattr(portable, "install", change)
    with pytest.raises(ValueError, match="已有素材"):
        portable.restore(target, archive)
    assert target.catalog() == before and path.read_bytes() == raw[::-1]
    assert set((target.root / "topics").glob("*.db")) == paths


def test_concurrent_restores_can_publish_only_one_complete_business(transfer, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    archive, target, business, files = transfer
    gate = Barrier(2, timeout=12)
    install = portable.install

    def together(*args):
        gate.wait()
        return install(*args)

    def run(_):
        try:
            return portable.restore(target, archive)["business"]
        except ValueError as exc:
            assert "业务已存在" in str(exc)
            return "already"

    monkeypatch.setattr(portable, "install", together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(run, range(2))) == {"already", business}
    assert len([t for t in target.catalog()["topics"] if t["business_id"] == business]) == 2
    assert all((target.root / name).read_bytes() == raw for name, raw in files.items())

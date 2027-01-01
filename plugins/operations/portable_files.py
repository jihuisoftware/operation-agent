"""Coordinate portable media and private restore links without replacing existing files."""
import hashlib
import json
from pathlib import Path
import re
import stat

from . import folder_files

MARKER = "install.json"
TOPIC = re.compile(r"[a-f0-9]{32}\.db")
MEDIA = re.compile(r"(?:assets|reference-images)-[a-f0-9]{64}(?:\.(?:jpeg|jpg|webp|png))?")


def prefix(business):
    return f".operations-restore-{business}-"


def _media_stat(target, size):
    if target.parent.is_symlink():
        raise ValueError("素材目录不允许为链接")
    try:
        info = target.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
        raise ValueError("已有素材与备份不匹配")
    return _version(info)


def _version(info):
    # Reading can update the access time without changing the contents.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_media(target, info):
    with target.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != target.stem or _version(target.lstat()) != info:
            raise ValueError("已有素材与备份不匹配")


def stage_media(root, staging, archive, files):
    existing = {}
    for name, size in files.items():
        target = root / name
        info = _media_stat(target, size)
        if info is not None:
            _check_media(target, info)
            existing[name] = info
            continue
        # The same image can be an original and a separate, read-only reference.
        path = staging / (target.parent.name + "-" + target.name)
        raw = archive.read(name)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != target.stem:
            raise ValueError("备份素材校验失败")
        path.write_bytes(raw)
    return existing


def pending_media(root, staging, files, existing):
    # Keep large-file hashing outside the directory write lock. Recheck a
    # changed file, including media another import published during staging.
    for name, size in files.items():
        target = root / name
        info = _media_stat(target, size)
        if info is not None:
            if info != existing.get(name):
                _check_media(target, info)
            continue
        if name in existing:
            raise ValueError("已有素材在恢复期间被移除，请重新核对")
        target.parent.mkdir(exist_ok=True)
        yield staging / (target.parent.name + "-" + target.name), target


def _signature(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _copy_id(info):
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]


def _copy_marker(source):
    return source.with_name(source.name + ".copy")


def publish_exclusive(source, target):
    def remember(created):
        # Persist the identity before writing even the first byte. A digest alone
        # cannot distinguish a truncated import from a file that predates it.
        with _copy_marker(source).open("x", encoding="utf-8") as marker:
            json.dump(_copy_id(created), marker)

    return folder_files.publish_exclusive(source, target, copy_opened=remember)


def _same_prefix(source, target, length):
    with source.open("rb") as complete, target.open("rb") as partial:
        while length:
            size = min(length, 1024 * 1024)
            part = partial.read(size)
            if len(part) != size or complete.read(size) != part:
                return False
            length -= size
        return not partial.read(1)


def _recover_copy(source, target, *, media):
    marker = _copy_marker(source)
    if not marker.is_file() or marker.is_symlink():
        return
    try:
        created = json.loads(marker.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError):
        return
    if not target.parent.is_symlink() and target.is_file() and not target.is_symlink():
        info = target.lstat()
        if (_copy_id(info) == created and (not media or info.st_size < source.stat().st_size)
                and _same_prefix(source, target, info.st_size)):
            folder_files.unlink_created(target, info)
    marker.unlink()


def mark(staging):
    # The directory transaction serializes this marker with retry cleanup. A
    # different process still preparing its files has no marker and is left alone.
    files = {path.name: _signature(path) for path in staging.iterdir()}
    (staging / MARKER).write_text(json.dumps({"stage": staging.name, "files": files}), encoding="utf-8")


def _discard_stage(folder, topics, registered):
    marker = folder / MARKER
    if folder.is_symlink() or not folder.is_dir() or marker.is_symlink() or not marker.is_file():
        return
    try:
        record = json.loads(marker.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError):
        return
    if not isinstance(record, dict) or record.get("stage") != folder.name:
        return
    files = record.get("files")
    if not isinstance(files, dict) or not any(TOPIC.fullmatch(name) for name in files):
        return
    for name, signature in files.items():
        if not (TOPIC.fullmatch(name) or MEDIA.fullmatch(name)):
            continue
        source = folder / name
        if source.is_symlink() or not source.is_file() or _signature(source) != signature:
            continue
        if TOPIC.fullmatch(name):
            if name in registered:
                continue
            target = topics / name
            folder_files.unlink_created(target, source.lstat())
            _recover_copy(source, target, media=False)
        else:
            # Fully copied content-addressed media may already be shared.
            parent, filename = name.rsplit("-", 1)
            _recover_copy(source, folder.parent / parent / filename, media=True)
        source.unlink()
    if set(folder.iterdir()) == {marker}:
        marker.unlink()
        folder.rmdir()


def recover(directory, db, business):
    topics = directory.root / "topics"
    if topics.is_symlink():
        raise ValueError("主题目录无效")
    registered = {Path(row[0]).name for row in db.execute("SELECT file FROM topics")}
    for folder in directory.root.glob(prefix(business) + "*"):
        _discard_stage(folder, topics, registered)

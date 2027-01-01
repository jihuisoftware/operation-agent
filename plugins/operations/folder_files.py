"""Materialize reviewable files without ever replacing an operator's edits."""

import errno
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .business_folders import binding, component, online, rooted

KINDS = {"asset", "source_image", "content", "report"}


def image_record_key(db, kind, identity, data):
    # Both resources may have identical bytes but independent publishing permissions.
    if kind == "asset" or kind == "source_image" and data.get("file") == identity:
        db.execute(
            "UPDATE objects SET id=? WHERE kind='source_image' AND id=?",
            ("reference-image:" + identity, identity),
        )
    if kind == "source_image" and data.get("file") == identity:
        return "reference-image:" + identity
    return identity


def description(store, kind, identity, data):
    if data.get("debug_id"):
        return None
    topic = store.scope["id"]
    # Topic names can repeat and change. The ID keeps the directory stable.
    prefix = f"主题/{topic}"
    if kind == "asset":
        if data.get("revoked") or not data.get("authorized"):
            return None
        return (
            "",
            "共享素材/" + component(data["name"]),
            identity,
            None,
            data.get("file", ""),
        )
    if kind == "source_image":
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
            data.get("mime"), ""
        )
        return (
            topic,
            f"{prefix}/参考图片/{component(identity)}{suffix}",
            identity,
            None,
            data.get("file", ""),
        )
    if kind == "content" and data.get("body"):
        name = component(data.get("title", "稿件"))
        text = f"# {data.get('title', '')}\n\n{data['body']}\n"
        folder = "稿件"
    elif (
        kind == "report"
        and data.get("markdown")
        and ":manual:" not in identity
        and data.get("phase", "completed") == "completed"
    ):
        name, text, folder = (
            component(data.get("day", identity)),
            data["markdown"],
            "日报",
        )
    else:
        return None
    raw = text.encode()
    digest = hashlib.sha256(raw).hexdigest()
    tag = hashlib.sha256(identity.encode()).hexdigest()[:10]
    return topic, f"{prefix}/{folder}/{name}-{tag}-{digest[:8]}.md", digest, raw, ""


def queue(store, db, kind, identity, data):
    if not store.workspace or kind not in KINDS:
        return False
    business = store.scope["business_id"]
    if not db.execute(
        "SELECT 1 FROM directory.business_folders WHERE business_id=?", (business,)
    ).fetchone():
        return False
    info = description(store, kind, identity, data)
    if info is None:
        return False
    topic, name, digest, raw, original = info
    db.execute(
        """INSERT OR IGNORE INTO directory.business_files
        (business_id,topic,kind,record,digest,relative,state,payload,original)
        VALUES (?,?,?,?,?,?,'pending',?,?)""",
        (business, topic, kind, identity, digest, name, raw, original),
    )
    return True


def immutable_file(store, kind, filename):
    if not isinstance(filename, str) or not filename or Path(filename).name != filename:
        raise ValueError("文件记录无效")
    if kind == "source_image":
        from .source_media import directory

        return directory(store) / filename
    from plugins.plugin_storage import plugin_data_dir

    return plugin_data_dir("operations") / "assets" / filename


def verified_bytes(store, kind, identity, filename):
    if store and store.workspace:
        topic = "" if kind == "asset" else store.scope["id"]
        with store.workspace.connection() as db:
            row = db.execute(
                """SELECT f.relative,b.path,b.business_id FROM business_files f
                JOIN business_folders b USING(business_id) WHERE f.business_id=? AND topic=? AND kind=?
                AND record=? AND f.state='saved'""",
                (store.scope["business_id"], topic, kind, identity),
            ).fetchone()
        if row:
            path = rooted(online(row), row["relative"])
            if path.is_file():
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() == identity:
                    return raw
    raw = immutable_file(store, kind, filename).read_bytes()
    if hashlib.sha256(raw).hexdigest() != identity:
        raise ValueError("文件内容与已保存版本不一致")
    return raw


def publish_exclusive(temporary, dest, *, copy_opened=None):
    try:
        os.link(temporary, dest)
    except OSError as exc:
        if exc.errno not in {errno.ENOTSUP, errno.EPERM, errno.ENOSYS, errno.EACCES}:
            raise
        # FAT/exFAT do not support hard links. Never replace an existing external file.
        import shutil

        created = None
        try:
            with temporary.open("rb") as source, dest.open("xb") as target:
                created = os.fstat(target.fileno())
                if copy_opened is not None:
                    copy_opened(created)
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
                created = os.fstat(target.fileno())
            return created
        except BaseException:
            # Never turn a failed exclusive open into permission to remove a
            # preexisting file. A replacement during the copy also belongs to its owner.
            if created is not None:
                unlink_created(dest, created, partial=True)
            raise


def unlink_created(path, created, *, partial=False):
    if path.parent.is_symlink():
        return
    try:
        current = path.lstat()
    except FileNotFoundError:
        return
    if not created.st_ino or not os.path.samestat(current, created):
        return
    if not partial and (current.st_size, current.st_mtime_ns) != (created.st_size, created.st_mtime_ns):
        return
    path.unlink(missing_ok=True)


def put_file(root, relative, raw, digest):
    path = rooted(root, relative)
    parent = root
    for part in path.relative_to(root).parts[:-1]:
        parent = rooted(root, parent.relative_to(root) / part)
        parent.mkdir(exist_ok=True)
    # Publish a complete temporary file exclusively. An external edit never becomes an overwrite target.
    with NamedTemporaryFile(dir=path.parent, prefix=".hermes-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        for index in range(10000):
            dest = (
                path
                if not index
                else path.with_name(f"{path.stem}-{digest[:10]}-{index}{path.suffix}")
            )
            rooted(root, dest.relative_to(root))
            try:
                publish_exclusive(temporary, dest)
            except FileExistsError:
                if (
                    dest.is_file()
                    and hashlib.sha256(dest.read_bytes()).hexdigest() == digest
                ):
                    return dest.relative_to(root).as_posix()
                continue
            if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                raise ValueError("写入后的文件校验失败")
            return dest.relative_to(root).as_posix()
        raise ValueError("存在过多同名文件，请整理业务文件夹")
    finally:
        temporary.unlink(missing_ok=True)


def pending_bytes(store, row):
    if row["payload"] is not None:
        return row["payload"]
    kind, record = row["kind"], row["record"]
    if row["original"]:
        return immutable_file(store, kind, row["original"]).read_bytes()
    # Older pending rows only contain the identity and expected digest.
    with store.connection() as db:
        objects = db.execute("""SELECT data FROM objects WHERE kind=? AND id IN (?,?)
            UNION ALL SELECT json_extract(data,'$.content') FROM objects
            WHERE ?='content' AND kind='content_edit_history' AND json_extract(data,'$.content_id')=?""",
            (kind, record, 'reference-image:' + record if kind == 'source_image' else record, kind, record)).fetchall()
        if kind == 'asset':
            shared = db.execute("SELECT data FROM directory.resources WHERE business_id=? AND kind='asset' AND id=?",
                                (store.scope['business_id'], record)).fetchall()
            objects = shared or objects
    for obj in objects:
        info = description(store, kind, record, json.loads(obj[0]))
        if info and info[2] == row["digest"]:
            return info[3] if info[3] is not None else immutable_file(store, kind, info[4]).read_bytes()
    raise ValueError("原记录已缺失或版本不匹配，无法恢复待写文件")


def flush(store, kind, identity):
    business = store.scope["business_id"]
    topic = "" if kind == "asset" else store.scope["id"]
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(
            """SELECT rowid,* FROM business_files WHERE business_id=? AND topic=? AND kind=?
            AND record=? AND state='pending'""",
            (business, topic, kind, identity),
        ).fetchall()
        errors = []
        for row in rows:
            try:
                root = online(binding(store.workspace, business))
                raw = pending_bytes(store, row)
                if hashlib.sha256(raw).hexdigest() != row["digest"]:
                    raise ValueError("原文件校验失败")
                path = put_file(root, row["relative"], raw, row["digest"])
                db.execute(
                    "UPDATE business_files SET relative=?,state='saved',detail='' WHERE rowid=?",
                    (path, row["rowid"]),
                )
            except (OSError, ValueError) as exc:
                db.execute(
                    "UPDATE business_files SET detail=? WHERE rowid=?",
                    (str(exc), row["rowid"]),
                )
                errors.append(str(exc))
    return "；".join(dict.fromkeys(errors))


def pending_writes(store):
    with store.workspace.connection() as db:
        return db.execute(
            """SELECT DISTINCT kind,record FROM business_files
               WHERE business_id=? AND topic IN ('',?) AND state='pending'""",
            (store.scope['business_id'], store.scope['id']),
        ).fetchall()


def retry_pending(store):
    errors = []
    for kind, record in pending_writes(store):
        error = flush(store, kind, record)
        if error:
            errors.append(f"{record}：{error}")
    if errors:
        raise ValueError("；".join(errors))

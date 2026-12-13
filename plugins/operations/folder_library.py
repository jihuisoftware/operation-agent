"""Operator-initiated browsing, referencing and import of business-owned files."""

import base64
import hashlib
import json
import os
from pathlib import Path
import uuid

from .business_folders import binding, component, online, rooted
from .folder_files import publish_exclusive, put_file

LIMIT = 20 * 1024 * 1024


def location(store):
    record = binding(store.workspace, store.scope["business_id"])
    if not record:
        raise ValueError("请先在业务管理中设置工作文件夹")
    return online(record)


def browse(store, parent=""):
    from .recycle_materials import file_marker
    root = location(store)
    base = rooted(root, parent)
    with store.connection() as db:
        hidden={r[0] for r in db.execute("SELECT id FROM objects WHERE kind='hidden_file'")}
        linked = {
            r[0]
            for r in db.execute(
                "SELECT json_extract(data,'$.folder_file') FROM objects WHERE kind='file_reference'"
            )
        }
        saved = {
            r["relative"]: dict(r)
            for r in db.execute(
                "SELECT relative,topic,kind,record,digest FROM directory.business_files WHERE business_id=?",
                (store.scope["business_id"],),
            )
        }
    rows = []
    for file in base.iterdir():
        if (
            file.name.startswith(".")
            or file.is_symlink()
            or not (file.is_file() or file.is_dir())
        ):
            continue
        path = file.relative_to(root).as_posix()
        if file.is_file() and file_marker(root,path) in hidden:
            continue
        record = saved.get(path, {})
        rows.append(
            {
                "path": path,
                "name": file.name,
                "folder": file.is_dir(),
                "referenced": path in linked,
                "manuscript": record.get("kind") == "content"
                and record["topic"] == store.scope["id"],
            }
        )
    return sorted(rows, key=lambda r: (not r["folder"], r["name"]))


def raw_file(store, relative):
    file = rooted(location(store), relative)
    if not file.is_file() or file.stat().st_size > LIMIT:
        raise ValueError("请选择不超过 20 MB 的普通文件")
    with file.open("rb") as reader:
        raw = reader.read(LIMIT + 1)
    if not raw or len(raw) > LIMIT:
        raise ValueError("文件为空或超过大小上限")
    return file, raw


def upload(store, name, data):
    if len(data) > LIMIT * 4 // 3 + 4:
        raise ValueError("文件超过 20 MB")
    raw = base64.b64decode(data, validate=True)
    if not raw or len(raw) > LIMIT:
        raise ValueError("请选择不超过 20 MB 的文件")
    if Path(name).suffix.lower() in {".xlsx", ".csv"}:
        raise ValueError("业务表格请使用业务数据导入以设置读取权限")
    return put_file(
        location(store),
        "业务原件/" + component(name),
        raw,
        hashlib.sha256(raw).hexdigest(),
    )


def retire_private_copy(file, raw):
    # Claim the directory entry before verification; a concurrent replacement at the old
    # name belongs to its writer. Restore a changed file without replacing that writer.
    held = file.with_name(f".hermes-private-{uuid.uuid4().hex}")
    file.rename(held)
    try:
        if (
            held.is_symlink()
            or not held.is_file()
            or held.stat().st_size != len(raw)
            or held.read_bytes() != raw
        ):
            raise ValueError("文件已更改，原件已保留")
    except (ValueError, OSError):
        dest = (
            file
            if not os.path.lexists(file)
            else file.with_name(
                f"{file.stem}-保留-{uuid.uuid4().hex[:10]}{file.suffix}"
            )
        )
        if held.is_symlink():
            dest.symlink_to(os.readlink(held))
        elif held.is_file():
            publish_exclusive(held, dest)
        else:
            raise ValueError(f"文件类型已变，请检查 {held}")
        held.unlink()
        raise
    held.unlink()


def reference(store, relative, action):
    file, raw = raw_file(store, relative)
    digest = hashlib.sha256(raw).hexdigest()
    if action == "private":
        if file.suffix.lower() not in {".csv", ".xlsx"}:
            raise ValueError("仅支持 CSV 和 XLSX")
        from .business_store import upload as private_upload

        preview = private_upload(
            store, {"name": file.name, "data": base64.b64encode(raw).decode()}
        )
        retire_private_copy(rooted(location(store), relative), raw)
        return preview
    if action == "revision":
        return edited_draft(store, relative, raw, digest)
    if action == "asset":
        if file.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError("此文件不是支持的图片")
        result = store.add_asset(file.name, raw, True)
    elif action == "source" and file.suffix.lower() in {".md", ".txt"}:
        from .policy import local_day, now_iso
        from .source_documents import prepared
        from .source_library import reuse

        version, policy = store.policy()
        text = raw.decode("utf-8-sig")
        result = store.put(
            "source",
            {
                "title": file.stem,
                **prepared(text),
                "state": "read",
                "url": "",
                "collected_at": now_iso(),
                "scope_topic": policy["topic"],
                "day": local_day(policy),
                "folder_file": relative,
                "visibility": "internal",
            },
            "folder-source:" + hashlib.sha256((relative + "\0" + digest).encode()).hexdigest(),
        )
        reuse(store, result, {"enabled": True, "version": version})
    elif action == "link" and file.suffix.lower() not in {".xlsx", ".csv"}:
        result = digest
    else:
        raise ValueError("此类型请使用对应的导入流程")
    store.put(
        "file_reference",
        {"folder_file": relative, "target": result},
        "file-ref:" + hashlib.sha256((relative + digest).encode()).hexdigest(),
    )
    return {"id": result}


def edited_draft(store, relative, raw, digest):
    with store.connection() as db:
        row = db.execute(
            """SELECT record,digest FROM directory.business_files WHERE business_id=? AND topic=? AND
            kind='content' AND relative=?""",
            (store.scope["business_id"], store.scope["id"], relative),
        ).fetchone()
    if not row or row["digest"] == digest:
        raise ValueError("请选择当前主题已在外部修改的稿件")
    from . import writing_drafts as drafts
    from .policy import now_iso
    from .writing_document import from_plain
    from .writing_origin import initial

    text = raw.decode("utf-8-sig")
    title, _, body = text.partition("\n")
    token = uuid.uuid5(
        uuid.NAMESPACE_URL, store.scope["id"] + row["record"] + digest
    ).hex
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM objects WHERE id=?", (drafts.key(token),)
        ).fetchone():
            return {"draft": token}
        data = initial(db, {"from_content": row["record"]})
        assets = json.loads(
            db.execute(
                "SELECT data FROM objects WHERE kind='content' AND id=?",
                (row["record"],),
            ).fetchone()[0]
        ).get("asset_ids", [])
        data["document"] = from_plain(
            body.strip() if title.startswith("# ") else text, assets
        )
        if title.startswith("# "):
            data["title"] = title[2:].strip()
        drafts.fields(data)
        stamp = now_iso()
        data.update(
            id=token,
            revision=1,
            created=stamp,
            updated=stamp,
            archived=False,
            folder_revision=True,
            input_digest=drafts.input_digest(data),
        )
        drafts.store_draft(db, data)
    return {"draft": token}

"""Portable business data. Restore publishes a new paused directory entry, never a live queue."""

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from hermes_platform.disk import available
from . import portable_citations, portable_creative, portable_effects, portable_handoffs, portable_layouts, portable_phone, portable_trials
from . import portable_assets, portable_files, portable_site_replies, portable_writing
from .folder_files import publish_exclusive as publish_backup, unlink_created
from .portable_files import publish_exclusive
from .policy import DEFAULT, now_iso, stored_policy, validate_policy
from .store import Store, encoded
from .training import transfer as training_transfer
from .web_draft_transfer import portable_guard

OBJECTS = {
    "content",
    "declined_content",
    "content_edit_history",
    "writing_draft",
    "training_archive",
    "source",
    "source_image",
    "asset",
    "metric",
    "report",
    "review",
    "publication_snapshot",
    "manual_conclusion",
    "content_release",
    "restored_receipt",
}
RESOURCES = {
    "experience",
    "experience_version",
    "brand",
    "knowledge",
    "direction_history",
    "operator_setting",
    "assistant_portrait",
}


def inactive(settings):
    return {
        **stored_policy(settings),
        "enabled": False,
        "paused": True,
        "account_id": "",
        "web_distribution": False,
        "scheduled_inboxes": {},
        "inbox_drafts": [],
        "web_visual_fallback": False,
        "web_visual_controls": False,
        "publish_method": "normal",
        "allowed": dict.fromkeys(DEFAULT["allowed"], False),
        "receive": dict.fromkeys(("reply", "dm", "follow"), False),
        "receive_reactions": False,
    }


def snapshot_topic(store, db, directory_db):
    version, policy = db.execute(
        "SELECT version,data FROM settings WHERE id=1"
    ).fetchone()
    rows = []
    for record in db.execute(
        "SELECT id,kind,data,created FROM objects WHERE kind IN (SELECT value FROM json_each(?))",
        (encoded(sorted(OBJECTS)),),
    ):
        row = {**dict(record), "data": json.loads(record["data"])}
        if row["data"].get("debug_id"):
            continue
        if row["kind"] == "training_archive":
            training_transfer.check(row, store.scope["business_id"], store.scope["id"])
        portable_creative.capture(db, store.scope, row)
        rows.append(row)
    rows.extend(training_transfer.capture(db, store, json.loads(policy)))
    from .evidence_storage import redact

    receipts = [
        {**dict(r), "result": redact(json.loads(r["result"] or "{}"))}
        for r in db.execute("SELECT id,day,kind,state,created,result FROM actions")
    ]
    effects, phones = portable_effects.capture(directory_db, db, store.scope)
    handoffs = portable_handoffs.capture(directory_db, db, store.scope, effects)
    restored_policy = inactive(json.loads(policy))
    return dict(
        id=store.scope["id"],
        name=store.scope["name"],
        version=version,
        policy=restored_policy,
        objects=rows,
        receipts=receipts,
        effects=effects,
        **portable_citations.capture(db, store.scope, restored_policy, rows),
        **portable_guard(store.scope["business_id"], store.scope["id"], effects),
        **portable_site_replies.guard(store.scope["business_id"], store.scope["id"], effects),
        **portable_phone.capture(directory_db, db, store.scope, json.loads(policy), rows, effects, phones),
        **handoffs,
        **portable_trials.capture(db, rows),
    )


def _schema(topics):
    if any(t.get("phone_activity") for t in topics):
        return 6
    if any(t.get("trial_transfers") for t in topics):
        return 5
    if any(t.get("trial_checks") for t in topics):
        return 4
    return 3 if any(map(portable_layouts.has_checks, topics)) else 2


def export_business(directory, business, path):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise ValueError("请指定未使用的备份文件名")
    with directory.connection() as db:
        ids = [
            row[0]
            for row in db.execute(
                "SELECT id FROM topics WHERE business_id=? AND archived<2 ORDER BY id", (business,)
            )
        ]
    if not ids:
        raise ValueError("未找到要备份的业务")
    from types import SimpleNamespace

    stores = []
    for key in ids:
        scope = directory.resolve(business, key)
        source = directory.root / scope["file"]
        if (
            not source.is_file()
            or source.resolve().parent != (directory.root / "topics").resolve()
        ):
            raise ValueError("找不到完整的主题数据库")
        stores.append(SimpleNamespace(workspace=directory, scope=scope, path=source))
    with TemporaryDirectory(dir=path.parent) as temp, ExitStack() as stack:
        staged = Path(temp) / "snapshot.zip"
        # Acquire write reservations in stable topic order before the directory.
        # Register the directory first so the stack closes topic readers (which
        # may also read the directory) before its transaction commits.
        db = stack.enter_context(directory.connection())
        connections = []
        for store in stores:
            conn = stack.enter_context(closing(sqlite3.connect(store.path, timeout=5)))
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            connections.append(conn)
        db.execute("BEGIN IMMEDIATE")
        if ids != [
            row[0]
            for row in db.execute(
                "SELECT id FROM topics WHERE business_id=? AND archived<2 ORDER BY id", (business,)
            )
        ]:
            raise ValueError("主题有变动，请重新备份")
        name, category = db.execute(
            "SELECT name,category FROM businesses WHERE id=?", (business,)
        ).fetchone()
        resources = [
            dict(row)
            for row in db.execute(
                "SELECT kind,id,data,created FROM resources WHERE business_id=?",
                (business,),
            )
            if row["kind"] in RESOURCES
        ]
        with ZipFile(staged, "x", compression=ZIP_DEFLATED) as archive:
            topics = [
                snapshot_topic(store, conn, db)
                for store, conn in zip(stores, connections, strict=True)
            ]
            files = portable_assets.capture(db, business, stores, topics, archive)
            base = portable_citations.envelope(topics, _schema(topics))
            manifest = encoded(
                dict(
                    **portable_creative.envelope(topics, base),
                    business=business,
                    name=name,
                    category=category,
                    topics=topics,
                    resources=resources,
                    files=files,
                    created=now_iso(),
                )
            ).encode()
            archive.writestr("manifest.json", manifest)
            archive.writestr("manifest.sha256", hashlib.sha256(manifest).hexdigest())
        staged.chmod(0o600)
        verify(staged)
        publish_backup(staged, path)
    return {"topics": len(ids), "files": len(files), "bytes": path.stat().st_size, "pending": pending_count(topics)}


def pending_count(topics):
    return sum(row["state"] == "pending" for topic in topics for row in topic["effects"])


def _check_schema(schema, topics):
    if schema == 6 and not any(t.get("phone_activity") for t in topics):
        raise ValueError(portable_phone.INVALID)
    if schema == 3 and not any(map(portable_layouts.has_checks, topics)):
        raise ValueError("备份缺少迁移页面核对记录")
    if schema == 4 and not any(t.get("trial_checks") for t in topics):
        raise ValueError(portable_trials.INVALID)
    if schema == 5 and not any(t.get("trial_transfers") for t in topics):
        raise ValueError(portable_handoffs.INVALID)


def inspect(archive):
    if (
        archive.getinfo("manifest.json").file_size > 128 * 1024 * 1024
        or archive.getinfo("manifest.sha256").file_size != 64
    ):
        raise ValueError("清单大小无效")
    raw = archive.read("manifest.json")
    if hashlib.sha256(raw).hexdigest().encode() != archive.read("manifest.sha256"):
        raise ValueError("备份清单校验失败")
    data = json.loads(raw)
    if (
        type(data["schema"]) is not int
        or data["schema"] not in (1, 2, 3, 4, 5, 6, portable_citations.FORMAT, portable_creative.FORMAT)
        or not data["topics"]
        or not re.fullmatch("[a-f0-9]{32}", data["business"])
    ):
        raise ValueError("不支持的业务备份版本或业务标识")
    from .assistant_portraits import KIND,verify as verify_portrait
    for item in data["resources"]:
        if item["kind"]==KIND:
            record=json.loads(item["data"])
            verify_portrait(record)
            if item["id"]!=record["id"]:
                raise ValueError("助手头像引用不匹配")
    referenced = set()
    if len({t["id"] for t in data["topics"]}) != len(data["topics"]):
        raise ValueError("备份包含重复主题")
    schema = portable_citations.base_schema(portable_creative.unwrap(data))
    seen = set()
    for topic in data["topics"]:
        if not re.fullmatch("[a-f0-9]{32}", topic["id"]):
            raise ValueError("主题标识无效")
        if schema == 1:
            topic["effects"] = list(portable_effects.legacy(topic))
        portable_effects.validate(topic.get("effects"), seen)
        guard = portable_site_replies.guard(data["business"], topic["id"], topic["effects"])
        if topic.get("site_reply_guard") != guard.get("site_reply_guard"):
            raise ValueError(portable_site_replies.INVALID)
        portable_citations.verify(data["business"], topic)
        expected = portable_guard(data["business"], topic["id"], topic["effects"])
        if topic.get("draft_fill_guard") != expected.get("draft_fill_guard"):
            raise ValueError("网页草稿防重记录缺失或已变化，请使用完整备份")
        portable_phone.verify(data["business"], topic, schema)
        portable_handoffs.verify(data["business"], topic, schema)
        portable_layouts.prepare(topic, schema)
        portable_trials.verify(topic, schema)
        if schema >= 2:
            portable_effects.check_receipts(topic)
        _inspect_objects(data, topic, referenced)
    _check_schema(schema, data["topics"])
    if (
        referenced != set(data["files"])
        or len(archive.infolist()) != len(referenced) + 2
    ):
        raise ValueError("备份文件清单不匹配")
    for name, size in data["files"].items():
        if (
            size > 20 * 1024 * 1024
            or archive.getinfo(name).file_size != size
            or hashlib.sha256(archive.read(name)).hexdigest() != Path(name).stem
        ):
            raise ValueError("备份素材校验失败")
    return data


def _inspect_objects(data, topic, referenced):
    keys = set()
    for row in topic["objects"]:
        if row["kind"] not in OBJECTS:
            raise ValueError("不支持的备份记录")
        if not isinstance(row.get("id"), str) or not row["id"] or row["id"] in keys:
            raise ValueError("备份中的主题记录编号无效或重复")
        keys.add(row["id"])
        if row["kind"] == "writing_draft":
            portable_writing.verify(data["business"], topic["id"], row)
        if row["kind"] == "training_archive":
            training_transfer.check(row, data["business"], topic["id"])
        portable_creative.verify(data, topic, row)
        if row["kind"] in portable_assets.FILES:
            referenced.add(portable_assets.media_name(row, data["business"], topic["id"]))


def verify(path):
    with ZipFile(path) as archive:
        data = inspect(archive)
        return dict(
            name=data["name"],
            topics=len(data["topics"]),
            files=len(data["files"]),
            created=data["created"],
            schema=data["schema"],
            pending=pending_count(data["topics"]),
        )


def rebuild(topic, path):
    policy = inactive(topic["policy"])
    validate_policy(policy)
    store = Store(path)
    with store.connection() as db:
        db.execute(
            "UPDATE settings SET data=?,version=? WHERE id=1",
            (encoded(policy), topic["version"]),
        )
        for row in topic["objects"]:
            value = portable_citations.restore(db, row) if "cited_editions" in row else row["data"]
            kind = row["kind"]
            identity = row["id"]
            if kind == "content_release":
                kind = "restored_receipt"
                identity = "archive:" + identity
            if kind == "content":
                value.pop("automatic_review", None)
                value.update(ready=False, review_pending=True, require_operator_release=True, state="needs_review")
                portable_creative.restore(db, row)
            if kind == "declined_content":
                value.pop("automatic_review", None)
                value.update(ready=False, review_pending=False, require_operator_release=True, state="declined")
                value["editorial_hold"]["transferred"] = True
            if kind in portable_assets.FILES:
                value["authorized"] = False
            db.execute(
                "INSERT INTO objects VALUES (?,?,?,?)",
                (
                    identity,
                    kind,
                    encoded(value),
                    row["created"],
                ),
            )
        portable_trials.rebuild(db, topic)
        portable_layouts.rebuild(db, topic)
        for receipt in topic["receipts"]:
            db.execute(
                "INSERT INTO objects VALUES (?,'restored_receipt',?,?)",
                ("history:" + receipt["id"], encoded(receipt), receipt["created"]),
            )
    with store.connection() as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("恢复数据库校验失败")


def restore(directory, path):
    with ZipFile(path) as archive:
        data = inspect(archive)
        with directory.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM businesses WHERE id=?", (data["business"],)
            ).fetchone():
                raise ValueError("业务已存在，请在新配置空间恢复")
            portable_files.recover(directory, db, data["business"])
        free = available(directory.root)
        if (
            free is None
            or free
            < sum(data["files"].values())
            + 3 * archive.getinfo("manifest.json").file_size
            + 32 * 1024 * 1024
        ):
            raise ValueError("无法确认有足够恢复空间")
        with TemporaryDirectory(dir=directory.root, prefix=portable_files.prefix(data["business"])) as temp:
            staging = Path(temp)
            existing = portable_files.stage_media(directory.root, staging, archive, data["files"])
            sources = {}
            for topic in data["topics"]:
                source = staging / (uuid.uuid4().hex + ".db")
                rebuild(topic, source)
                sources[topic["id"]] = source
            install(directory, data, staging, sources, existing)
    return {"business": data["business"], "paused": True, "topics": len(data["topics"]),
            "pending": pending_count(data["topics"])}


def _rollback_file(db, target, info):
    # A signal can arrive between a successful commit and disarming the stack.
    if db.in_transaction:
        unlink_created(target, info)


def _publish(db, source, target, rollback):
    # Register before linking: an interruption can arrive after link() succeeds
    # but before publish_exclusive returns. A copied file has its own identity.
    rollback.callback(_rollback_file, db, target, source.lstat())
    copied = publish_exclusive(source, target)
    if copied is not None:
        rollback.callback(_rollback_file, db, target, copied)


def install(directory, data, staging, sources, existing):
    business = data["business"]
    with directory.connection() as db, ExitStack() as rollback:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM businesses WHERE id=?", (business,)).fetchone():
            raise ValueError("业务已存在，请在新配置空间恢复")
        account = uuid.uuid4().hex
        db.execute("INSERT INTO accounts(id) VALUES (?)", (account,))
        db.execute(
            "INSERT INTO businesses(id,name,category,paused,account) VALUES (?,?,?,1,?)",
            (business, data["name"], data["category"], account),
        )
        for item in data["resources"]:
            if item["kind"] not in RESOURCES:
                raise ValueError("不支持的业务资源")
            value = json.loads(item["data"])
            if item["kind"] == "experience" and value.get("question"):
                value["status"] = "observing"
            if item["kind"] == "operator_setting" and item["id"] == "browse":
                value["enabled"] = False
            db.execute(
                "INSERT INTO resources VALUES (?,?,?,?,?)",
                (business, item["kind"], item["id"], encoded(value), item["created"]),
            )
        portable_assets.install(db, business, data["topics"])
        (directory.root / "topics").mkdir(exist_ok=True)
        if (directory.root / "topics").is_symlink():
            raise ValueError("主题目录无效")
        portable_files.mark(staging)
        for topic in data["topics"]:
            source = sources[topic["id"]]
            filename = "topics/" + source.name
            db.execute(
                "INSERT INTO topics VALUES (?,?,?,?,0)",
                (topic["id"], business, topic["name"], filename),
            )
            portable_effects.install(db, business, topic)
            _publish(db, source, directory.root / filename, rollback)
        for source, target in portable_files.pending_media(directory.root, staging, data["files"], existing):
            _publish(db, source, target, rollback)
        db.commit()
        rollback.pop_all()


def local_copy(store):
    from .storage_inventory import ensure_capacity

    ensure_capacity(store)
    folder = store.workspace.root / "backups"
    if folder.is_symlink():
        raise ValueError("备份目录无效")
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / ("operations-" + uuid.uuid4().hex + ".zip")
    result = export_business(store.workspace, store.scope["business_id"], path)
    return {**result, "location": str(path)}


def main():
    import argparse
    from .workspaces import Workspaces

    parser = argparse.ArgumentParser(
        description="离线业务备份、校验与暂停恢复。请先退出运营，妥善保存包含经营资料的文件。"
    )
    parser.add_argument("operation", choices=["list", "export", "verify", "restore"])
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--business")
    args = parser.parse_args()
    if args.operation != "list" and not args.path:
        parser.error("请提供本地备份文件路径")
    if args.operation == "list":
        result = [(r["id"], r["name"]) for r in Workspaces().catalog()["businesses"]]
    elif args.operation == "export":
        result = export_business(Workspaces(), args.business, args.path)
    elif args.operation == "verify":
        result = verify(args.path)
    else:
        result = restore(Workspaces(), args.path)
    print(encoded(result))


if __name__ == "__main__":
    main()

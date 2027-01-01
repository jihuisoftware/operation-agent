"""Read and edit two local working copies across real desktop runtimes without starting a browser."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from package_upgrade import BASE, build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

DRAFT = "local-notebook"
TITLE = "街角随记"
BODY = ["这家店的门牌是蓝色的。", "院子里有一棵老树。"]
EXTRA = "\n补充一段现场记录。"


def seed(store, index):
    from io import BytesIO
    from PIL import Image
    from plugins.operations import writing_drafts as drafts
    from plugins.operations.writing_document import from_plain

    version, policy = store.policy()
    policy.update(topic=f"街区{index + 1}", goal="整理走访笔记", style="只记当天所见", paused=True)
    store.configure(policy, version)
    images = []
    originals = {}
    for color in (("blue", "green") if not index else ("green", "blue")):
        stream = BytesIO()
        Image.new("RGB", (16, 16), color).save(stream, "PNG")
        images.append(store.add_asset(color + ".png", stream.getvalue(), True))
        originals[color] = b64encode(stream.getvalue()).decode()
    store.put("source", {"text": BODY[index], "title": TITLE, "scope_topic": policy["topic"]}, "notes")
    document = from_plain(BODY[index], images)
    document["content"][0]["content"][0]["marks"] = [{"type": "bold"}]
    fields = dict(title=TITLE, document_version=1, document=document, source_ids=["notes"], cover_asset_id=images[0])
    request = dict(id=DRAFT, request_id="new", first_save=fields)
    result = drafts.create(store, request)
    enforce(drafts.create(store, request) == result, "首次保存重复生效")
    return dict(id=store.scope["id"], images=images, digest=result["input_digest"], originals=originals)


def edit(store, expected):
    from plugins.operations import writing_drafts as drafts

    with store.connection() as db:
        draft = drafts.read(db, DRAFT)
    fields = drafts.fields(draft)
    fields["document"]["content"][0]["content"].extend([{"type": "hardBreak"}, {"type": "text", "text": EXTRA[1:]}])
    request = dict(fields, expected_revision=1, request_id="append")
    result = drafts.save(store, DRAFT, request)
    enforce(result["revision"] == 2 and result == drafts.save(store, DRAFT, request), "编辑回执重放产生新版本")
    expected.update(digest=result["input_digest"], edit=request)


def verify(store, expected, index, stage):
    from plugins.operations import writing_drafts as drafts
    from plugins.operations.publication_snapshot import asset_bytes
    from plugins.operations.writing_document import project

    policy = store.policy()[1]
    enforce(policy["topic"] == f"街区{index + 1}" and policy["style"] == "只记当天所见"
            and not policy["enabled"] and policy["paused"], "主题设置发生变化")
    with store.connection() as db:
        draft = drafts.read(db, DRAFT)
        enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "主题库校验未通过")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone(),
                "工作草稿产生了执行任务")
        # The original 0.3.0 topic has no write-permit ledger until its first upgrade.
        if stage != "seed" or db.execute("SELECT 1 FROM sqlite_master WHERE name='write_permits'").fetchone():
            enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "草稿出现了写入许可")
    items = drafts.listing(store)["items"]
    enforce(len(items) == 1 and items[0]["id"] == DRAFT and draft["title"] == TITLE, "丢失本地草稿")
    enforce(draft["revision"] == (2 if "edit" in expected else 1)
            and draft["input_digest"] == expected["digest"] == drafts.input_digest(draft), "草稿版本或内容损坏")
    projection = project(draft["document"], draft["cover_asset_id"])
    enforce(projection["body"] == BODY[index] + (EXTRA if "edit" in expected else ""), "正文串到其他主题")
    enforce(draft["document"]["content"][0]["content"][0]["marks"] == [{"type": "bold"}], "富文本格式丢失")
    enforce(projection["asset_ids"] == expected["images"] and draft["cover_asset_id"] == expected["images"][0],
            "封面或图序错误")
    source, = store.objects("source")
    enforce(draft["source_ids"] == [source["id"]] and source["text"] == BODY[index], "引用关系错误")
    enforce(not store.objects("content") and not store.objects("content_release"), "草稿被意外送审")
    assets = {row["id"]: row for row in store.objects("asset")}
    for key in expected["images"]:
        asset = assets[key]
        enforce(sha256(asset_bytes(asset, store)).hexdigest() == key, "还原素材内容损坏")
        enforce(asset["authorized"] is (stage != "restore"), "素材授权状态错误")
    if stage == "restore":
        enforce(not any(policy["allowed"].values()) and store.scope["paused"], "恢复后权限未关闭")
    if stage in ("rollback", "return") and "edit" in expected:
        result = drafts.save(store, DRAFT, expected["edit"])
        enforce(result["revision"] == 2, "切换版本后重复执行编辑")


def check_restore(directory, backup):
    from plugins.operations import portable

    # Simulate a stale editor snapshot, even when the outer archive checksum is current.
    broken = backup.with_name("wrong-copy.zip")
    with ZipFile(backup) as archive, ZipFile(broken, "x") as target:
        manifest = json.loads(archive.read("manifest.json"))
        first, peer = manifest["topics"]
        draft, = (row for row in first["objects"] if row["kind"] == "writing_draft")
        draft["data"]["topic_id"] = peer["id"]
        raw = json.dumps(manifest, ensure_ascii=False).encode()
        target.writestr("manifest.json", raw)
        target.writestr("manifest.sha256", sha256(raw).hexdigest())
        for name in manifest["files"]:
            target.writestr(name, archive.read(name))
    before = directory.catalog()
    try:
        portable.restore(directory, broken)
    except ValueError as exc:
        enforce("草稿" in str(exc) and before == directory.catalog(), "未能在安装前识别跨主题草稿")
    else:
        raise RuntimeError("未拒绝主题错位的草稿")
    result = portable.restore(directory, backup)
    enforce(result["paused"] and result["topics"] == 2 and result["pending"] == 0, "还原结果异常")


def interrupt_restore(directory, backup):
    from plugins.operations import portable

    publish = portable.publish_exclusive

    def interrupt(source, target):
        result = publish(source, target)
        if target.parent == directory.root / "assets":
            os._exit(73)
        return result

    portable.publish_exclusive = interrupt
    portable.restore(directory, backup)
    raise RuntimeError("未在素材写入后中断")


def check_retry(directory, backup, business):
    before = directory.catalog()
    enforce(not any(item["id"] == business for item in before["businesses"]), "中断后暴露了部分业务")
    root = directory.root
    files = set((root / "topics").glob("*.db"))
    enforce(files and any((root / "assets").iterdir()), "未覆盖已写入主题及素材的中断")
    check_restore(directory, backup)
    with directory.connection() as db:
        registered = {root / row[0] for row in db.execute("SELECT file FROM topics")}
    current = set((root / "topics").glob("*.db"))
    enforce(current <= registered and len(current - files) == 2, "重复恢复后存在多余或缺失的主题")
    enforce(not list(root.glob(".operations-restore-*")), "仍有未清理的恢复暂存目录")


def prepare_library(directory, data):
    from io import BytesIO
    from PIL import Image
    from plugins.operations import recycle, workspace_resources

    business = data["business"]
    first, second = data["topics"]
    owner = directory.store(business, first["id"])
    stale = directory.store(business, second["id"])
    withdrawn = first["images"][0]
    workspace_resources.withdraw_asset(owner, withdrawn)
    revision = next(row["consent_revision"] for row in owner.objects("asset") if row["id"] == withdrawn)
    enforce(not any(row.get("revoked") for row in stale.objects("asset")), "未留下旧授权副本")

    # Only the temporary topic receives this third image before its removal.
    scratch = directory.create("临时相册", business=business)["topic_id"]
    stream = BytesIO()
    Image.new("RGB", (8, 12), "orange").save(stream, "PNG")
    key = directory.store(business, scratch).add_asset("落日.png", stream.getvalue(), True)
    request = dict(kind="topic", business_id=business, topic_id=scratch)
    preview = recycle.change(directory, {**request, "action": "preview"})
    recycle.change(directory, {**request, "action": "delete", "ticket": preview["ticket"]})
    return dict(extra=key, withdrawn=withdrawn, revision=revision)


def check_library(directory, data):
    from plugins.operations.publication_snapshot import asset_bytes

    expected = data["library"]
    for entry in reversed(data["topics"]):
        store = directory.store(data["business"], entry["id"])
        images = {row["id"]: row for row in store.objects("asset")}
        enforce(set(images) == {*entry["images"], expected["extra"]}, "共享原图丢失或串入其他业务")
        enforce(all(image["authorized"] is False for image in images.values()), "恢复后重新授予了素材权限")
        extra = images[expected["extra"]]
        enforce(sha256(asset_bytes(extra, store)).hexdigest() == expected["extra"], "共享图片与原件不符")
        prior = images[expected["withdrawn"]]
        enforce(prior.get("revoked") and prior.get("consent_revision") == expected["revision"], "旧副本覆盖撤回记录")


def archive_library(directory, data, path):
    from plugins.operations import portable, service

    owner, peer = data["topics"]
    key = owner["images"][0]
    stale = directory.store(data["business"], peer["id"])
    store = directory.store(data["business"], owner["id"])
    service.revoke_asset(store, key)
    image = next(row for row in store.objects("asset") if row["id"] == key)
    enforce(image.get("revoked") and not any(row.get("revoked") for row in stale.objects("asset")),
            "旧版未产生一新一旧两份记录")
    portable.export_business(directory, data["business"], path)
    data.update(withdrawn=key, revision=image.get("consent_revision"))


def restore_library(directory, data, path):
    from plugins.operations import portable

    result = portable.restore(directory, path)
    enforce(result["paused"] and not result["pending"], "旧备份恢复状态异常")
    for index in (1, 0):
        entry = data["topics"][index]
        store = directory.store(data["business"], entry["id"])
        verify(store, entry, index, "restore")
        image = next(row for row in store.objects("asset") if row["id"] == data["withdrawn"])
        enforce(image.get("revoked") and image.get("consent_revision") == data["revision"], "旧备份撤回记录丢失")


def confirm_original(directory, data):
    from plugins.operations import writing_drafts as drafts, writing_images

    entry, peer = data["topics"]
    store = directory.store(data["business"], entry["id"])
    checked = drafts.editor_choices(store, DRAFT, "", "")["image_review"]
    cover, picture = checked["items"]
    enforce(cover["state"] == "revoked" and not cover.get("proof"), "撤回图片不应提供直接授权")
    enforce(picture["state"] == "unconfirmed" and picture["id"] == entry["images"][1], "待核对图片不符")
    request = dict(asset_id=picture["id"], proof=picture["proof"], expected_revision=checked["revision"],
                   authorized=True, name="green.png", data=entry["originals"]["green"])
    try:
        writing_images.confirm(store, DRAFT, {**request, "data": entry["originals"]["blue"]})
    except ValueError as exc:
        enforce("原图不一致" in str(exc), "核对原图前发生异常")
    else:
        raise RuntimeError("另一张图片错误通过核对")
    with store.connection() as db:
        before = drafts.read(db, DRAFT)
    result = writing_images.confirm(store, DRAFT, request)
    enforce(result["id"] == picture["id"], "授权了另一张图片")
    with store.connection() as db:
        enforce(drafts.read(db, DRAFT) == before, "授权改变了工作草稿")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "授权派发了任务")
    sibling = directory.store(data["business"], peer["id"])
    images = sibling.objects("asset")
    enforce([row["id"] for row in images if row["authorized"]] == [picture["id"]], "授权范围发生变化")
    status = drafts.editor_choices(sibling, DRAFT, "", "")["image_review"]
    enforce([row["state"] for row in status["items"]] == ["confirmed", "revoked"], "第二个主题的图片顺序或权限异常")


def step(stage, root, source, data):
    enforce(root.name.startswith("ops-local-workspace-") and Path(os.environ["HERMES_HOME"]).is_relative_to(root),
            "仅在隔离配置中演练")
    sys.addaudithook(offline)
    from plugins.operations import portable, writing_drafts, workspaces

    for module in (portable, writing_drafts, workspaces):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "使用的不是指定包内代码")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(root), "工作区超出临时目录")
    backup = root / "notebooks.zip"
    legacy = root / "legacy-library.zip"
    if stage == "legacy-import":
        restore_library(directory, data, legacy)
        if data.get("confirm_original"):
            confirm_original(directory, data)
        return data
    if stage in ("seed", "legacy-export"):
        first = directory.store()
        business = first.scope["business_id"]
        second = directory.create("第二册", business=business)["topic_id"]
        data.update(business=business, topics=[seed(first, 0), seed(directory.store(business, second), 1)])
        if stage == "legacy-export":
            archive_library(directory, data, legacy)
            return data
    elif stage == "interrupt":
        interrupt_restore(directory, backup)
    elif stage == "restore":
        if data.get("interrupted"):
            check_retry(directory, backup, data["business"])
        else:
            check_restore(directory, backup)
        if data.get("library"):
            check_library(directory, data)
    for index, entry in enumerate(data["topics"]):
        store = directory.store(data["business"], entry["id"])
        if (stage, index) in (("upgrade", 0), ("rollback", 1)):
            edit(store, entry)
        verify(store, entry, index, stage)
    if stage == "restore" and data.get("confirm_original"):
        confirm_original(directory, data)
    if stage == "return":
        if data.get("shared_assets"):
            data["library"] = prepare_library(directory, data)
        result = portable.export_business(directory, data["business"], backup)
        count = 3 if data.get("library") else 2
        enforce(result["files"] == count and portable.verify(backup)["topics"] == 2, "素材去重或备份清单异常")
    return data


def run(args):
    commit = build_commit(args.app, args.built_from)
    legacy = build_commit(args.legacy_app, args.legacy_from)
    with TemporaryDirectory(prefix="ops-local-workspace-") as folder:
        root = Path(folder).resolve()
        env = isolated_profile(root)
        data = {"shared_assets": args.shared_assets or args.confirm_original, "confirm_original": args.confirm_original}
        final = ("interrupt", "restore") if args.interrupt_restore else ("restore",)
        archives = ("legacy-export", "legacy-import") if data["shared_assets"] else ()
        for stage in ("seed", "upgrade", "rollback", "return", *final, *archives):
            if stage == "legacy-export":
                data = {"confirm_original": args.confirm_original}
            if stage == final[0] or stage in archives:
                fresh = root / stage
                fresh.mkdir()
                env = isolated_profile(fresh)
            old = stage in ("seed", "rollback", "legacy-export")
            python, source, variables = interpreter(args.legacy_app if old else args.app, legacy if old else commit, env)
            result = subprocess.run([*python, "-B", str(Path(__file__).resolve()), "--stage", stage, str(source)],
                                    input=json.dumps(data), env=variables, cwd=root, text=True, check=stage != "interrupt",
                                    stdout=subprocess.PIPE, timeout=90)
            if stage == "interrupt":
                enforce(result.returncode == 73, "未命中指定的本地导入中断点")
                data["interrupted"] = True
            else:
                data = json.loads(result.stdout)
            print(stage, (legacy if old else commit)[:10], "ok", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--stage":
        print(json.dumps(step(sys.argv[2], Path.cwd().resolve(), Path(sys.argv[3]).resolve(), json.load(sys.stdin))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--legacy-app", type=Path, required=True)
        parser.add_argument("--built-from", required=True)
        parser.add_argument("--legacy-from", default=BASE)
        parser.add_argument("--interrupt-restore", action="store_true", help="在临时配置中断素材安装并重新恢复")
        parser.add_argument("--shared-assets", action="store_true", help="核对未同步的共享原图与撤回记录")
        parser.add_argument("--confirm-original", action="store_true", help="核对共享图片并用原始测试文件逐张确认")
        run(parser.parse_args())

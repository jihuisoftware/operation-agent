"""Restore synthetic writing drafts and exercise only the packaged macOS editor across versions."""
import argparse
from base64 import b64decode
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from local_workspace_upgrade import BODY, DRAFT, TITLE, seed
from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

ARCHIVES = ("before-save", "after-save")


def prepare(directory, data, archive):
    from plugins.operations import business_run, portable
    from plugins.operations.dashboard.workspace_api import selection

    result = portable.restore(directory, archive)
    enforce(result["paused"] and result["topics"] == 2 and not result["pending"], "恢复后业务状态不符")
    with directory.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        business_run.select(directory, db, None)
    selection({"business_id": data["business"], "topic_id": data["topics"][0]["id"]})


def check_draft(draft, entry, stage, index):
    from plugins.operations import writing_drafts as drafts
    from plugins.operations.writing_document import project

    renamed = stage != "restore" and index == 0
    appended = stage in ("rollback", "return") and index == 0
    enforce(draft["revision"] == 1 + int(renamed) + int(appended), "出现多余修订或未保存")
    expected = TITLE + " · 续写" if renamed else TITLE
    enforce(draft["title"] == expected and drafts.input_digest(draft) == draft["input_digest"], "标题或保存摘要不符")
    if not appended:
        enforce(drafts.input_digest({**draft, "title": TITLE}) == entry["digest"], "文档、来源或封面意外变化")
    view = project(draft["document"], draft["cover_asset_id"])
    enforce(view["body"] == BODY[index] + ("门口放着两盆花。" if appended else ""), "旧版编辑内容丢失或重复")
    enforce(view["asset_ids"] == entry["images"] and draft["cover_asset_id"] == entry["images"][0], "配图顺序变化")
    enforce(draft["source_ids"] == ["notes"] and not draft["original"], "引用或原创声明意外变化")


def peer_edit(directory, stage):
    from plugins.operations import writing_drafts as drafts
    from plugins.operations.writing_document import from_plain

    scope = directory.catalog()["selection"]
    store = directory.store(scope["business_id"], scope["topic_id"])
    enforce(store.scope["paused"], "并发改稿演练只能用于已暂停的临时业务")
    item, = (row for row in drafts.listing(store)["items"] if row["title"] == "临时笔记")
    expected, text = {"peer-first": (1, "另一个窗口的初稿。"), "peer-next": (2, "另一个窗口的修订。")}[stage]
    with store.connection() as db:
        current = drafts.read(db, item["id"])
    body = dict(drafts.fields(current), document=from_plain(text), expected_revision=expected, request_id=stage)
    result = drafts.save(store, item["id"], body)
    enforce(result["revision"] == expected + 1, "独立写入未生成预期修订")
    return result


def check_first_input(store, expected, conflict):
    from plugins.operations import writing_drafts as drafts
    from plugins.operations.writing_document import project

    copies = [row for row in store.objects("writing_draft") if row["title"] == "临时笔记"]
    if not expected:
        enforce(not copies, "未保存的输入串入其他主题或提前写入后台")
        return
    if conflict:
        kept, = (row for row in store.objects("writing_draft") if row["title"] == "保留现场记录")
        enforce(len(copies) == 1 and kept["revision"] == 1, "工作副本重复或丢失")
        with store.connection() as db:
            source = drafts.read(db, kept["copied_from"])
        enforce(source["revision"] == 3 and project(source["document"])["body"] == "另一个窗口的修订。",
                "保留两版时覆盖了后台修改")
        copies = [kept]
    enforce(len(copies) == 1 and copies[0]["revision"] == 1, "首次保存重复或未落盘")
    enforce(project(copies[0]["document"])["body"] == "记得问店主店名的来历。", "恢复后保存的内容不完整")


def backup_paths(directory):
    paths = {path.name: path for path in (directory.root / "backups").glob("*.zip")}
    order = json.loads(Path("archive-order.json").read_text(encoding="utf-8"))
    enforce(len(order) == len(paths) == 2 and set(order) == set(paths), "备份文件数量或显示的位置不符")
    return {stage: str(paths[name]) for stage, name in zip(ARCHIVES, order, strict=True)}


def inspect(directory, data, stage):
    from plugins.operations import writing_drafts as drafts

    confirmed = stage in ("upgrade", "rollback", "return")
    first = data["topics"][0]["images"][0]
    for index, entry in enumerate(data["topics"]):
        store = directory.store(data["business"], entry["id"])
        with store.connection() as db:
            draft = drafts.read(db, DRAFT)
            for table in ("actions", "commands", "write_permits"):
                enforce(not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone(), "出现未要求的任务或许可")
            enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "主题库完整性检查失败")
        check_draft(draft, entry, "return" if stage in ARCHIVES else stage, index)
        if data["first_input"]:
            extra = stage in ("return", "after-save") and index == 0
            conflict = extra and data["draft_conflict"]
            check_first_input(store, extra, conflict)
            enforce(len(store.objects("writing_draft")) == 1 + int(extra) + int(conflict), "工作稿数量不符")
        authorized = {item["id"]: item.get("consent_revision") for item in store.objects("asset")
                      if item["authorized"] and not item.get("revoked")}
        if stage == "upgrade" and index == 0:
            data["consent"] = authorized.get(first)
            enforce(data["consent"], "未生成新授权编号")
        enforce(authorized == ({first: data["consent"]} if confirmed else {}), "授权范围或授权编号变化")
        enforce(store.scope["paused"] and not store.objects("content"), "业务恢复执行或工作稿被提交")
    if stage == "return" and data["backup_drafts"]:
        data["archives"] = backup_paths(directory)
    return data


def probe(stage, root, source, data):
    enforce(root.name.startswith("operations-upgrade-") and Path(os.environ["HERMES_HOME"]).is_relative_to(root),
            "窗口演练只能使用隔离配置")
    sys.addaudithook(offline)
    from plugins.operations import portable, workspaces, writing_drafts

    for module in (portable, workspaces, writing_drafts):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "运行时代码不在指定应用包中")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(root), "业务目录超出临时空间")
    archive = root / "workspace.zip"
    if stage in ("peer-first", "peer-next"):
        return peer_edit(directory, stage)
    if stage == "seed":
        store = directory.store()
        business = store.scope["business_id"]
        other = directory.create("第二册", business=business)["topic_id"]
        first = seed(store, 0)
        for color in ("blue", "green"):
            (root / f"{color}.png").write_bytes(b64decode(first["originals"][color], validate=True))
        data.update(business=business, topics=[first, seed(directory.store(business, other), 1)])
        portable.export_business(directory, business, archive)
        return data
    if stage == "restore":
        prepare(directory, data, archive)
    elif stage in ARCHIVES:
        saved = Path(data["archives"][stage])
        enforce(saved.resolve(strict=True).is_relative_to(root / "home"), "备份超出隔离环境")
        prepare(directory, data, saved)
    return inspect(directory, data, stage)


def window(root, app, commit, node, stage, env, data):
    options = ["--first-input"] if data["first_input"] and stage == "return" else []
    if options and data["backup_drafts"]:
        options.append("--backup-drafts")
    if options and data["draft_conflict"]:
        options.append("--draft-conflict")
    subprocess.run([node, Path(__file__).resolve().with_name("package-window.mjs"), app, commit, stage, "--local-writing", *options],
                   env=env, cwd=root, check=True, timeout=260)


def run(args):
    current = args.app.resolve(strict=True), build_commit(args.app, args.built_from)
    legacy = args.legacy_app.resolve(strict=True), build_commit(args.legacy_app, args.legacy_from)
    node = args.desktop_node.resolve(strict=True)
    with TemporaryDirectory(prefix="operations-upgrade-") as folder:
        root = Path(folder).resolve()
        initial = root / "initial"
        initial.mkdir()
        old_env, new_env = isolated_profile(initial), isolated_profile(root)
        backup = args.backup_drafts or args.draft_conflict
        data = {"first_input": args.first_input or backup, "backup_drafts": backup, "draft_conflict": args.draft_conflict}
        archives = ARCHIVES if backup else ()
        for stage in ("seed", "restore", "upgrade", "rollback", "return", *archives):
            app, commit = legacy if stage in ("seed", "rollback") else current
            env = old_env if stage == "seed" else new_env
            if stage in ARCHIVES:
                destination = root / stage
                destination.mkdir()
                env = isolated_profile(destination)
            python, source, variables = interpreter(app, commit, env)
            if stage in ("upgrade", "rollback", "return"):
                window(root, app, commit, node, stage, {**env, "HERMES_RUNTIME_DIR": variables["HERMES_RUNTIME_DIR"]},
                       data)
            result = subprocess.run([*python, "-B", Path(__file__).resolve(), "--probe", stage, source],
                                    input=json.dumps(data), env=variables, cwd=root, text=True, check=True,
                                    stdout=subprocess.PIPE, timeout=90)
            data = json.loads(result.stdout)
            print(stage, commit[:10], "local data verified", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--probe":
        print(json.dumps(probe(sys.argv[2], Path.cwd().resolve(), Path(sys.argv[3]).resolve(), json.load(sys.stdin))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--built-from", required=True)
        parser.add_argument("--legacy-app", type=Path, required=True)
        parser.add_argument("--legacy-from", required=True)
        parser.add_argument("--desktop-node", type=Path, required=True)
        parser.add_argument("--first-input", action="store_true", help="核对第一次保存前的本机暂存、删除与恢复")
        parser.add_argument("--backup-drafts", action="store_true", help="核对备份前提示及显式保存前后的两份归档")
        parser.add_argument("--draft-conflict", action="store_true", help="用另一个包内进程改稿，核对两版和分别还原结果")
        run(parser.parse_args())

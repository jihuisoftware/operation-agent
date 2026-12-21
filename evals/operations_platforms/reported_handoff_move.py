"""Move one reported pilot through a previous preview in fresh offline interpreters."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from package_trial import seed, URL
from package_upgrade import archived_plugin, build_commit, enforce, interpreter, isolated_profile
from trial_sighting_rollback import EARLY, PREVIEW
from upgrade_probe import offline


def prepare(store, root):
    from plugins.operations import phone_drafts, platform_trials, portable

    day = seed(store)
    ctx = dict(epoch=store.scope["run_epoch"], account=store.scope["account"])
    card, = phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]
    body = dict(ctx, id=card["id"], revision=card["revision"], event=str(uuid4()), device="b" * 64)
    approval = phone_drafts.handle(store, dict(body, action="trial_prepare"))
    phone_drafts.handle(store, dict(body, action="trial_read", review=approval["review"]))
    held, = phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]
    receipt = platform_trials.record(store, card["id"], dict(epoch=ctx["epoch"], action="release", revision=0,
        published_day=day, account_id="private-account", url=URL+"post/one", handoff_version=held["handoff"]["version"]))
    path = root / "reported.zip"
    portable.export_business(store.workspace, store.scope["business_id"], path)
    with ZipFile(path) as bundle:
        text = bundle.read("manifest.json").decode()
        for secret in (body["device"], body["event"], approval["review"], receipt["url"], "private-account",
                       held["handoff"]["version"], store.objects("platform_draft")[0]["body"]):
            enforce(secret not in text, "备份带出交接内容或账号")
    data = dict(business=store.scope["business_id"], topic=store.scope["id"], reference=held["handoff"]["reference"])
    (root / "expect.json").write_text(json.dumps(data))


def check(directory, archive, expected, current):
    from plugins.operations import phone_drafts, platform_trials, portable, portable_effects

    business = expected["business"]
    enforce(portable.verify(archive)["schema"] == 5, "未保留格式 5 交接记录")
    status = portable.restore(directory, archive)
    enforce(status["paused"] and not status["pending"], "恢复自动启用或要求重新确认原登记")
    ctx = dict(action="list", business=business, epoch=directory.catalog()["run_epoch"])
    row, = portable_effects.review(directory, ctx)["items"]
    enforce(row["reference"] == expected["reference"] and row["state"] == "applied"
            and "review" not in row and "effect" not in row, "已登记状态丢失或泄露操作凭据")
    store = directory.store(business, expected["topic"])
    enforce(not store.objects("trial_handoff") and not store.objects("platform_receipt")
            and not store.objects("platform_draft"), "恢复出可操作的原稿或交接")
    directory.update_state("businesses", business, "resume")
    store = directory.store(business, expected["topic"])
    seed(store)
    binding = dict(epoch=store.scope["run_epoch"], account=store.scope["account"])
    card, = phone_drafts.handle(store, dict(binding, action="trial_list"))["items"]
    enforce(card["transfer_block"] == "applied", "同文试稿仍可再次传送")
    if current:
        plan, = platform_trials.drafts(store)
        enforce(plan["transfer_block"] == "applied", "工作台未显示迁移记录")
    try:
        phone_drafts.handle(store, dict(binding, id=card["id"], action="trial_prepare", revision=card["revision"],
                                        device="a" * 64, event=str(uuid4())))
    except ValueError as exc:
        enforce("迁移" in str(exc), "重传因无关错误被拒")
    else:
        raise RuntimeError("迁移后再次发放传送许可")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "产生外发动作")


def stage(mode, source):
    root = Path.cwd()
    enforce(root.name.startswith("operations-reported-") and Path(os.environ["HERMES_HOME"]) == root / "home/profile",
            "仅接受隔离目录")
    sys.addaudithook(offline)
    import plugins
    if mode in ("previous", "unsupported"):
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import portable, workspaces, phone_drafts
    for module in (portable, workspaces, phone_drafts):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "加载了错误的版本")
    directory = workspaces.Workspaces(root / mode)
    if mode == "prepare":
        prepare(directory.store(), root)
        return
    expected = json.loads((root / "expect.json").read_text())
    archive = root / "reported.zip"
    if mode == "unsupported":
        try:
            portable.restore(directory, archive)
        except ValueError as exc:
            enforce("版本" in str(exc), "旧版因无关原因拒绝导入")
        else:
            raise RuntimeError("不支持格式 5 的旧版接受了归档")
        with directory.connection() as db:
            enforce(not db.execute("SELECT 1 FROM businesses WHERE id=?", (expected["business"],)).fetchone(), "部分安装")
        return
    check(directory, root / "again.zip" if mode == "return" else archive, expected, mode != "previous")
    if mode == "previous":
        portable.export_business(directory, expected["business"], root / "again.zip")


def run(root, args):
    env = isolated_profile(root)
    current = interpreter(args.app, build_commit(args.app, args.built_from), env)
    app, early = args.legacy_app, args.early
    commit = EARLY if early else PREVIEW
    previous = interpreter(app, commit, env) if app else archived_plugin(root, current, commit)
    for mode, (python, source, values) in (("prepare", current), ("unsupported" if early else "previous", previous),
                                           ("original" if early else "return", current)):
        subprocess.run([*python, "-B", str(Path(__file__).resolve()), mode, str(source)], cwd=root, env=values,
                       timeout=60, check=True)
    print(commit[:10], "旧版拒绝且无残留" if early else "旧版恢复并再次迁移", "新版仅一条已登记记录，无传稿或发帖")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"prepare", "previous", "unsupported", "return", "original"}:
        stage(sys.argv[1], Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("--app", type=Path, help="Run export and final recovery in the packaged backend")
        parser.add_argument("--built-from", help="Full commit of the current app, defaults to HEAD")
        parser.add_argument("--legacy-app", type=Path)
        parser.add_argument("--early", action="store_true")
        args = parser.parse_args()
        with TemporaryDirectory(prefix="operations-reported-") as folder:
            run(Path(folder).resolve(), args)

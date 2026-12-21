"""Open one inbox with the last unnumbered plugin, upgrade, roll back, then re-open."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from package_upgrade import archived_plugin, build_commit, enforce, interpreter, isolated_profile
from upgrade_inbox import register
from upgrade_probe import offline

PRIOR = "4a1e0842b8d7efb24bc72b044bdb06ae5d64fdf1"
PRIOR_PACKAGE = "9441363579c3906a55edb7267cec3247ef39cebe"


def run(root, args):
    env = isolated_profile(root)
    if args.compare:
        (root / "compare").touch()
    commit = build_commit(args.app, args.built_from)
    current = interpreter(args.app, commit, env)
    previous = (interpreter(args.legacy_app, PRIOR_PACKAGE, env) if args.legacy_app
                else archived_plugin(root, current, PRIOR))
    stages = ["before", "upgrade", "rollback", "return"]
    if args.desktop_node:
        stages.append("after-window")
    for stage in stages:
        python, repo, variables = previous if stage in ("before", "rollback") else current
        if stage == "after-window":
            window = Path(__file__).with_name("package-window.mjs").resolve()
            subprocess.run([args.desktop_node.resolve(strict=True), window, args.app.resolve(strict=True),
                            commit, "return", "--comment-inbox"], cwd=root, env=env, check=True, timeout=310)
        subprocess.run([*python, "-B", Path(__file__).resolve(), "--probe", stage, str(repo)],
                       env=variables, cwd=root, check=True, timeout=60)


def compare_weak_lead(store, stage, rows):
    from plugins.operations import shared_inbox

    if stage == "upgrade":
        lead = rows[0]
        options = shared_inbox.handle(store, dict(action="compare_options", id=lead["id"],
                                                  review=lead["comparison"]["review"]))
        item, = options["items"]
        shared_inbox.handle(store, dict(action="remember_comparison", id=lead["id"],
                                        message=item["message"], review=item["review"]))
        saved = shared_inbox.listing(store)["items"][0]
        enforce(saved["state"] == "manual" and saved["comparison"]["comment"] == "fixturecomment",
                "旧线索不能升级为平台来源")
    elif stage == "rollback":
        enforce(rows[0]["state"] == "manual" and not rows[0]["comment"], "回退改变了线索的原始证据")
    else:
        with store.connection() as db:
            enforce(not db.execute("SELECT 1 FROM directory.phone_comment_checks").fetchone(),
                    "旧版撤回后仍保留人工对照")
        print("old withdrawal removed the manual comparison")


def exercise(stage, base):
    import plugins

    if base == Path.cwd() / "legacy":
        enforce(stage in ("before", "rollback"), "不得在升级后使用旧插件")
        plugins.__path__.insert(0, str(base / "plugins"))
    from plugins.operations import shared_inbox, workspaces

    enforce(Path(shared_inbox.__file__).resolve().is_relative_to(base), "未加载指定版本")
    store = workspaces.Workspaces().store()
    enforce(store.workspace.root.is_relative_to(Path.cwd()), "业务库不在临时目录")
    if stage == "before":
        register(store, enforce)
    original, retired = json.loads(Path("phone-comment-fixture.json").read_text())

    def send(share, action="receive", **fields):
        return shared_inbox.handle(store, {**share, "action": action, **fields})

    peer = Path("peer.json")
    if stage == "before":
        other = dict(original, event=str(uuid4()), device=original["device"][:8] + "d" * 56)
        result = send(other)
        enforce(result["state"] == "linked" and "sequence" not in result, "必须由未编号的旧版创建")
        peer.write_text(json.dumps(other))
        send(original, event=str(uuid4()), comment="")
        return
    other = json.loads(peer.read_text())
    rows = shared_inbox.listing(store)["items"]
    if Path("compare").is_file():
        compare_weak_lead(store, stage, rows)
    if stage == "rollback":
        # This code imports the original writer, including its positional INSERT.
        shared_inbox.handle(store, {"action": "withdraw", "id": rows[0]["id"]})
        send(other, event=str(uuid4()), comment="another")
        return
    expected = {"upgrade": [(1, 3), (2, 2), (1, 1)], "return": [(2, 4), (2, 2), (1, 1)],
                "after-window": [(2, 4), (1, 1)]}[stage]
    enforce([(row["phone"], row["sequence"]) for row in rows] == expected, "历史线索编号被复用或改变")
    for device, event in enumerate((original, other), start=1):
        receipt = dict(state="linked", phone=device, sequence=device)
        if stage == "after-window" and device == 2:
            receipt = {"state": "withdrawn"}
        enforce(send(event, "receipt") == receipt, "找回了其他来源")
    enforce(send(retired, "receipt") == {"state": "withdrawn"}, "撤回被撤销")
    with store.connection() as db:
        enforce(not db.execute("PRAGMA directory.foreign_key_check").fetchone(), "编号引用损坏")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions").fetchone(), "产生执行动作")
    print(stage, expected, "original receipts verified, no action")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        enforce(Path.cwd().name.startswith("operations-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home"
                and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "仅可使用临时演练配置")
        sys.addaudithook(offline)
        exercise(sys.argv[2], Path(sys.argv[3]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--compare", action="store_true", help="升级后人工对照无编号的线索，回退后用旧版撤回")
        parser.add_argument("--app", type=Path)
        parser.add_argument("--built-from")
        parser.add_argument("--legacy-app", type=Path, help="Unnumbered Mac build 9441363579")
        parser.add_argument("--desktop-node", type=Path, help="Run the final withdrawal through the packaged renderer")
        options = parser.parse_args()
        enforce(bool(options.app) == bool(options.legacy_app), "双包演练需要两个提交的应用")
        enforce(not options.desktop_node or options.app, "窗口演练需要打包应用")
        with TemporaryDirectory(prefix="operations-upgrade-") as folder:
            run(Path(folder).resolve(), options)

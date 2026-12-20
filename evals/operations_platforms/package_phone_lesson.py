"""Connect a disposable packaged desktop to one dedicated Android lesson emulator."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_transfer import install_transport
from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

APK = "7b4b2db472b394973106eba12930208a1f9922dc3b99526a120ace7dba48b32e"


def run(root, args):
    env = isolated_profile(root)
    node = args.desktop_node.resolve(strict=True)
    commit = build_commit(args.app, args.built_from)
    python, repo, variables = interpreter(args.app, commit, env)
    probe = [*python, "-B", Path(__file__).resolve(), "--probe", repo]
    subprocess.run([*probe, "setup"], cwd=root, env=variables, check=True, timeout=90)
    install_transport(root, node, "package-lesson-device.cjs")
    apk = args.apk.resolve(strict=True)
    enforce(hashlib.sha256(apk.read_bytes()).hexdigest() == APK, "需要已验证的教学场 2.0 APK")
    # Only the test runner needs the console's original disposable HOME.
    # Do not give the desktop process this directory or the emulator's keys.
    lab = Path(os.environ["ANDROID_AVD_HOME"]).resolve(strict=True).parent
    console = Path(os.environ["HOME"]).resolve(strict=True)
    enforce(console == lab / "user" and (lab / "avds/OPLessonATD.avd/config.ini").is_file()
            and (lab / "avds/OPLessonPeer.avd/config.ini").is_file(), "需要专用的双模拟器临时目录")
    command = [node, Path(__file__).with_name("package-window.mjs").resolve(), args.app.resolve(strict=True),
               commit, "return", "--phone-lesson", args.adb.resolve(strict=True), apk, console]
    if args.stop:
        command.append("--stop-at-grant")
    if args.simulate_focus:
        command.append("--simulate-focus")
    subprocess.run(command, cwd=root, env=env, check=True, timeout=310)
    subprocess.run([*probe, "stopped" if args.stop else "saved"], cwd=root, env=variables, check=True, timeout=90)


def inspect(repo, stage):
    from plugins.operations import manual_platforms, workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(repo), "必须使用包内业务插件")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(Path.cwd()), "必须使用临时业务库")
    store = directory.store()
    if stage == "setup":
        Path("lesson-directory").write_text(str(directory.path.relative_to(Path.cwd())))
        Path("lesson-topic").write_text(str(store.path.relative_to(Path.cwd())))
        manual_platforms.change(directory, dict(action="add_platform", account_id=store.scope["account"],
                               business_id=store.scope["business_id"], name="教学场", url="https://lesson.invalid/"))
        return
    with store.connection() as db:
        row, = db.execute("SELECT surface,saved,attempt FROM directory.lesson_board")
        enforce(row["surface"] == "phone" and (row["saved"] is None) == (stage == "stopped"), "练习卡状态不符")
        permit, = db.execute("SELECT attempt,operation FROM write_permits")
        enforce(permit["attempt"] == row["attempt"] and permit["operation"] == "lesson_card", "存卡许可归属不符")
        receipts = db.execute("SELECT attempt FROM write_receipts").fetchall()
        enforce([r[0] for r in receipts] == ([] if stage == "stopped" else [row["attempt"]]), "回执重复或丢失")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands WHERE kind!='account'").fetchone(),
                "出现外部动作或其他执行命令")
        state, = db.execute("SELECT json_extract(data,'$.stage') FROM directory.phone_lessons")
        enforce(state[0] == "verified", "教学未完成")
    print(stage, "one permit,", len(receipts), "card receipts, no external actions", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        enforce(Path.cwd().name.startswith("operations-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home"
                and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "仅限隔离演练")
        sys.addaudithook(offline)
        inspect(Path(sys.argv[2]), sys.argv[3])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        for key in ("app", "desktop-node", "adb", "apk"):
            parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--built-from")
        parser.add_argument("--simulate-focus", action="store_true")
        parser.add_argument("--stop", action="store_true", help="Stop sharing on the first emulator after permit issuance")
        with TemporaryDirectory(prefix="operations-upgrade-") as folder:
            run(Path(folder).resolve(), parser.parse_args())

"""Offline packaged trial handoff, followed by an independent restart and reconciliation."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_transfer import install_transport
from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

INBOX = "999e45a74abb93fca0f5beaa370073afb2fe3e34174dcf9638025ed648b6f1bb"
INBOX9 = "b02a64cd166674200dfcbd1358d8607c9f6b11d9cc29a4aa5a50c710a095e47e"
INBOX10 = "aad4965f6e70f2b328b05eb393672169d840d875027ef0853938268e3104a556"
COMPOSER = "07a3018678e912346f6c9d18be0f65005591b186e4c1c82d1b42c9dc1b68fb89"
URL = "https://reading.example.org/"


def seed(store):
    from plugins.operations import operator_memory, platform_discovery
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="离线试运营", goal="核对手机交接")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    scope = store.scope
    day = local_day(policy)
    platform_discovery.discover(store, day, [{"source_id": "book", "url": URL, "reason": "试稿演练"}],
                                [{"id": "book", "url": URL}])
    with store.workspace.connection() as db:
        candidate, = operator_memory.records(db, scope["business_id"], "candidate")
    for action in ("enroll", "manual"):
        candidate = operator_memory.decide(store, "candidate", candidate["id"],
                                           dict(epoch=scope["run_epoch"], revision=candidate["revision"], action=action))
    draft = dict(platform=candidate["platform"], account=candidate["account"], candidate_id=candidate["id"],
                 trial_started=candidate["started"], day=day, title="街角书店", body="周日见面。", metric="仅供离线核对")
    store.put("platform_draft", draft, "trial:" + candidate["id"] + ":" + day)
    return day


def inspect(repo, stage):
    from plugins.operations import platform_trials, workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(repo), "必须加载构建产物的业务插件")
    store = workspaces.Workspaces().store()
    enforce(store.workspace.root.is_relative_to(Path.cwd()), "必须使用临时配置")
    if stage in ("seed-reply", "check-reply"):
        import package_reply
        if stage == "seed-reply":
            package_reply.seed(store)
            Path("lesson-directory").write_text(str(store.workspace.path.relative_to(Path.cwd())))
        else:
            package_reply.verify(store)
        return
    if stage == "setup":
        day = seed(store)
        Path("lesson-directory").write_text(str(store.workspace.path.relative_to(Path.cwd())))
        Path("lesson-topic").write_text(str(store.path.relative_to(Path.cwd())))
        Path("trial-day").write_text(day)
        return
    row, = platform_trials.drafts(store)
    mark, = store.objects("trial_handoff")
    enforce(mark["held"], "交接状态丢失")
    if stage == "reported":
        receipt, = store.objects("platform_receipt")
        enforce(receipt["after_handoff"] and receipt["revision"] == 1 and receipt["content_id"] == row["id"]
                and receipt["account_id"] == "demo" and receipt["url"] == URL + "book"
                and receipt["day"] == row["day"], "登记作品或实际日期不符")
        enforce(not row["handoff"] and row["after_handoff"], "完成登记后仍显示待核对")
    else:
        enforce(row["handoff"] and not store.objects("platform_receipt"), "未决交接被自动登记或解除")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits UNION ALL "
                               "SELECT 1 FROM commands WHERE kind!='account'").fetchone(), "出现外部操作或写入许可")
    enforce(not store.objects("metric"), "演练不应产生经营指标")
    print("independent packaged check:", stage, "no external action, metric or permit", flush=True)


def prepare_inbox(root, node, apk, allowed):
    enforce(sha256(apk.read_bytes()).hexdigest() in allowed, "请选择对应演练的已核验收件 APK")
    lab = Path(os.environ["ANDROID_AVD_HOME"]).resolve(strict=True).parent
    console = Path(os.environ["HOME"]).resolve(strict=True)
    enforce(console == lab / "user" and (lab / "avds/OPLessonATD.avd/config.ini").is_file(), "需要专用模拟器")
    install_transport(root, node, "package-lesson-device.cjs")
    return console


def run(root, args):
    app = args.app.resolve(strict=True)
    env = isolated_profile(root)
    commit = build_commit(app, args.built_from)
    python, repo, variables = interpreter(app, commit, env)
    node = args.desktop_node.resolve(strict=True)
    allowed = (INBOX9, INBOX10) if args.reply_check else (INBOX, INBOX9, INBOX10)
    if args.reply_check:
        enforce(not args.interrupt and not args.composer, "回复核对无需试稿箱和样稿交接参数")
    else:
        enforce(args.composer and sha256(args.composer.read_bytes()).hexdigest() == COMPOSER, "只接受已核验的离线试稿箱")
    console = prepare_inbox(root, node, args.apk, allowed)
    probe = [*python, "-B", Path(__file__).resolve(), "--probe", repo]
    subprocess.run([*probe, "seed-reply" if args.reply_check else "setup"], cwd=root, env=variables, check=True, timeout=90)
    window = [node, Path(__file__).with_name("package-window.mjs").resolve(), app, commit, "return",
              "--phone-reply" if args.reply_check else "--phone-trial", args.adb.resolve(strict=True),
              args.apk.resolve(strict=True)]
    if not args.reply_check:
        window.append(args.composer.resolve(strict=True))
    window.append(console)
    if args.simulate_focus:
        window.append("--simulate-focus")
    if args.interrupt:
        window.append("--interrupt-trial")
    if args.reply_check:
        for command in (window, [*window, "--reopen-reply"]):
            subprocess.run(command, cwd=root, env=env, check=True, timeout=310)
            subprocess.run([*probe, "check-reply"], cwd=root, env=variables, check=True, timeout=90)
        return
    for reopen in (False, True):
        command = window + (["--reopen-trial"] if reopen else [])
        subprocess.run(command, cwd=root, env=env, check=True, timeout=310)
        stage = "held" if args.interrupt else "reported"
        subprocess.run([*probe, stage], cwd=root, env=variables, check=True, timeout=90)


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
        parser.add_argument("--composer", type=Path)
        parser.add_argument("--reply-check", action="store_true", help="Validate an assigned phone reply in the packaged UI")
        parser.add_argument("--built-from")
        parser.add_argument("--simulate-focus", action="store_true")
        parser.add_argument("--interrupt", action="store_true", help="Drop the transfer after the durable reservation")
        with TemporaryDirectory(prefix="operations-upgrade-") as folder:
            run(Path(folder).resolve(), parser.parse_args())

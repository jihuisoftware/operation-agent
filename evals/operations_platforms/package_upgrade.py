"""Exercise an ordinary v0.3.0 workspace through two upgrades and a rollback without any live account."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
BASE = "1992246c0c7014377bc097153f0225288217bcbb"


def enforce(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def runtime(app, commit):
    payload = app.resolve() / "Contents/Resources/agent-payload"
    enforce(payload.resolve(strict=True) == payload, "轻量包资源目录不能重定向")
    manifest = json.loads((payload / "manifest.json").read_bytes())
    enforce(manifest["target"] == "darwin-arm64" and manifest["ref"] == commit, "包的目标架构或提交不符")
    paths = {}
    for field in ("storePython", "sitePackages", "repoDir", "toolsDir"):
        path = (payload / manifest["runtime"][field]).resolve(strict=True)
        enforce(path.is_relative_to(payload), "轻量包运行时指向包外")
        paths[field] = path
    gateway = (payload / manifest["runtime"]["commands"]["hermes"]).resolve(strict=True)
    enforce(gateway.is_relative_to(payload), "轻量包网关入口指向包外")
    return paths


def interpreter(app, commit, env):
    if not app:
        return [sys.executable], ROOT, {**env, "PYTHONPATH": str(ROOT)}
    paths = runtime(app, commit)
    search_path = os.pathsep.join(str(paths[k]) for k in ("repoDir", "sitePackages"))
    return [str(paths["storePython"]), "-S"], paths["repoDir"], {
        **env, "PYTHONPATH": search_path, "HERMES_RUNTIME_DIR": str(paths["toolsDir"])}


def archived_plugin(root, current, commit=BASE):
    python, _, env = current
    code = subprocess.check_output(["git", "archive", commit, "plugins/operations"], cwd=ROOT, timeout=30)
    legacy = root / "legacy"
    with tarfile.open(fileobj=io.BytesIO(code), mode="r:") as bundle:
        bundle.extractall(legacy, filter="data")
    return python, legacy, env


def read_stage(root, stage, runtime_info, options, desktop_node, bundle, commit, environment):
    python, source, env = runtime_info
    probe = [*python, "-B", str(Path(__file__).with_name("upgrade_probe.py")), stage, str(source), *options]
    commands = [(probe, env, 90)]
    if desktop_node:
        probe.append("--desktop-window")
        renderer = [desktop_node.resolve(strict=True), Path(__file__).with_name("package-window.mjs").resolve(),
                    bundle.resolve(strict=True), commit, stage, *options]
        # Seed creates the topic once. On every switch let the actual application
        # open the previous version's database before the independent reader.
        commands.insert(1 if stage == "seed" else 0, (renderer, environment, 310))
    for command, variables, timeout in commands:
        subprocess.run(command, env=variables, cwd=root, timeout=timeout, check=True)


def build_commit(app, built_from):
    if built_from is not None:
        enforce(app and re.fullmatch("[a-f0-9]{40}", built_from), "请为应用提供构建提交的完整编号")
    return subprocess.check_output(["git", "rev-parse", "--verify", (built_from or "HEAD") + "^{commit}"],
                                     text=True, cwd=ROOT, timeout=10).strip()


def isolated_profile(root):
    home = root / "home"
    home.mkdir()
    profile = home / "profile"
    profile.mkdir()
    (profile / "config.yaml").write_text("{}")
    return {"HOME": str(home), "USERPROFILE": str(home), "PATH": os.defpath,
           "HERMES_HOME": str(profile), "HERMES_RUNTIME_DIR": str(root / "runtime"),
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
           "UV_OFFLINE": "1", "npm_config_offline": "true", "HERMES_DISABLE_LAZY_INSTALLS": "1"}


def run(root, app=None, built_from=None, *, options=(), legacy_app=None, restart_gateways=False, desktop_node=None):
    enforce("--trial-feedback" not in options or {"--region-articles", "--shortcut-privacy"}.issubset(options),
            "试跑反馈需要 --region-articles 和 --shortcut-privacy")
    enforce(not (restart_gateways or desktop_node) or (legacy_app and app), "后台和窗口演练需要新旧两个应用包")
    enforce(not (restart_gateways and desktop_node), "窗口演练已启动网关，请勿另选后台启动演练")
    commit = build_commit(app, built_from)
    env = isolated_profile(root)
    home = root / "home"
    current = interpreter(app, commit, env)
    legacy = interpreter(legacy_app, BASE, env) if legacy_app else archived_plugin(root, current)
    if restart_gateways:
        sys.path.insert(0, str(ROOT))
        from scripts.bundles.mac_compact_smoke import smoke
    for stage in ("seed", "upgrade", "rollback", "return"):
        old = stage in ("seed", "rollback")
        bundle = legacy_app if old else app
        if restart_gateways:
            # The packaged smoke check stops this profile's gateway before
            # starting it and always shuts it down before the next reader.
            smoke(bundle, home)
        read_stage(root, stage, legacy if old else current, options, desktop_node, bundle, BASE if old else commit, env)
    print(json.dumps({"base": BASE, "commit": commit, "runtime": "packaged" if app else "checkout",
                      "legacy_runtime": "packaged" if legacy_app else "plugin_archive",
                      "gateway_starts": 4 if restart_gateways or desktop_node else 0,
                      "desktop_windows": 4 if desktop_node else 0,
                      "scenarios": options,
                      "upgrades": 2, "rollback_reads": 1, "original_comment_commands": 1}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="Local compact .app to exercise")
    parser.add_argument("--legacy-app", type=Path, help="Use the original v0.3.0 .app runtime for seed and rollback")
    parser.add_argument("--restart-gateways", action="store_true", help="Start and stop each package in the same test profile")
    parser.add_argument("--desktop-node", type=Path, help="Node 22 binary for the real packaged window rehearsal")
    scenarios = {
        "--layout-holds": "Check publication and comment holds during a downgrade",
        "--trial-attribution": "Recheck disputed trial readings and obsolete weekly advice across a downgrade",
        "--pending-handoff": "Keep an unresolved phone handoff across a transfer and reject a legacy reader",
        "--comment-conflict": "Also preserve two contradictory comment receipts",
        "--due-publications": "Check overdue schedules cancelled on rollback",
        "--publication-samples": "Check web measurements and phone share withdrawal",
        "--lesson-board": "Check cross-device recovery of a pending offline card",
        "--cancel-reservation": "Check an explicitly cancelled offline reservation and a new approval",
        "--teaching-retention": "Purge a recycled test topic during rollback and verify teaching data retention",
        "--notification-handover": "Check the legacy scheduler after hand-back",
        "--web-handover": "Check old approvals after a sibling topic takes control",
        "--localized-articles": "Retain a localized lesson and matched phone URL",
        "--region-articles": "Keep named search results, a marked article body and a matched phone URL",
        "--trial-feedback": "Verify empty and duplicate trial counts on the repaired platform",
        "--shortcut-privacy": "Repair a hidden legacy platform link and check it survives rollback",
        "--article-capacity": "Verify phone share capacity, cleanup and receipt recovery across rollback",
        "--share-receipts": "Check phone counters and comment receipts and v0.3.0 route rejection",
        "--draft-sources": "Remove a broken citation from an old draft and verify the saved edit across rollback",
    }
    for flag, description in scenarios.items():
        parser.add_argument(flag, dest="options", action="append_const", const=flag, help=description)
    parser.add_argument("--built-from", help="Expected full build commit for a retained package, defaults to HEAD")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="operations-upgrade-") as folder:
        run(Path(folder).resolve(), args.app, args.built_from, options=args.options or (),
            legacy_app=args.legacy_app, restart_gateways=args.restart_gateways, desktop_node=args.desktop_node)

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
    manifest = json.loads((payload / "manifest.json").read_bytes())
    enforce(manifest["target"] == "darwin-arm64" and manifest["ref"] == commit, "包的目标架构或提交不符")
    paths = {}
    for field in ("storePython", "sitePackages", "repoDir", "toolsDir"):
        path = (payload / manifest["runtime"][field]).resolve(strict=True)
        enforce(path.is_relative_to(payload), "轻量包运行时指向包外")
        paths[field] = path
    return paths


def run(root, app=None, built_from=None, *, conflict=False, due=False, samples=False, lesson=False,
        handover=False, localized=False):
    if built_from is not None:
        enforce(app and re.fullmatch("[a-f0-9]{40}", built_from), "请为应用提供构建提交的完整编号")
    commit = subprocess.check_output(["git", "rev-parse", "--verify", (built_from or "HEAD") + "^{commit}"],
                                     text=True, cwd=ROOT, timeout=10).strip()
    code = subprocess.check_output(["git", "archive", BASE, "plugins/operations"], cwd=ROOT, timeout=30)
    legacy = root / "legacy"
    with tarfile.open(fileobj=io.BytesIO(code), mode="r:") as bundle:
        bundle.extractall(legacy, filter="data")
    home = root / "home"
    home.mkdir()
    profile = home / "profile"
    profile.mkdir()
    (profile / "config.yaml").write_text("{}")
    env = {"HOME": str(home), "USERPROFILE": str(home), "PATH": os.defpath,
           "HERMES_HOME": str(profile), "HERMES_RUNTIME_DIR": str(root / "runtime"),
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
           "UV_OFFLINE": "1", "npm_config_offline": "true", "HERMES_DISABLE_LAZY_INSTALLS": "1"}
    if app:
        paths = runtime(app, commit)
        python = [str(paths["storePython"]), "-S"]
        env["PYTHONPATH"] = os.pathsep.join(str(paths[k]) for k in ("repoDir", "sitePackages"))
        env["HERMES_RUNTIME_DIR"] = str(paths["toolsDir"])
        current = paths["repoDir"]
    else:
        python = [sys.executable]
        current = ROOT
        env["PYTHONPATH"] = str(ROOT)
    options = ["--comment-conflict"] if conflict else []
    if due:
        options.append("--due-publications")
    if samples:
        options.append("--publication-samples")
    if lesson:
        options.append("--lesson-board")
    if handover:
        options.append("--notification-handover")
    if localized:
        options.append("--localized-articles")
    for stage in ("seed", "upgrade", "rollback", "return"):
        subprocess.run([*python, "-B", str(Path(__file__).with_name("upgrade_probe.py")), stage, str(current), *options],
                       env=env, cwd=root, timeout=90, check=True)
    print(json.dumps({"base": BASE, "commit": commit, "runtime": "packaged" if app else "checkout",
                      "upgrades": 2, "rollback_reads": 1, "original_comment_commands": 1}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="Local compact .app to exercise")
    parser.add_argument("--comment-conflict", action="store_true", help="Also preserve two contradictory comment receipts")
    parser.add_argument("--due-publications", action="store_true", help="Check overdue schedules cancelled on rollback")
    parser.add_argument("--publication-samples", action="store_true", help="Check web measurements and phone share withdrawal")
    parser.add_argument("--lesson-board", action="store_true", help="Check cross-device recovery of a pending offline card")
    parser.add_argument("--notification-handover", action="store_true", help="Check the legacy scheduler after hand-back")
    parser.add_argument("--localized-articles", action="store_true", help="Retain a localized lesson and matched phone URL")
    parser.add_argument("--built-from", help="Expected full build commit for a retained package, defaults to HEAD")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="operations-upgrade-") as folder:
        run(Path(folder).resolve(), args.app, args.built_from, conflict=args.comment_conflict,
            due=args.due_publications, samples=args.publication_samples, lesson=args.lesson_board,
            handover=args.notification_handover, localized=args.localized_articles)

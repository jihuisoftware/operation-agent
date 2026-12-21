"""A previous desktop must not treat a selected lead as a free-form manual report."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile
from upgrade_probe import offline

PREVIEW = "3e7c0b0f8e7a8843771e1d965288fc9059a08d88"


def prepare(store):
    import trial_web
    import upgrade_articles as article
    from plugins.operations import phone_drafts

    version, policy = store.policy()
    policy.update(enabled=True, topic="公开演练", goal="跨版本登记")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    key, day, ctx, _ = trial_web.handoff(store, article.ORIGIN, article.PATH, manuscript=(article.TITLE, article.TEXT))
    article.create(store, "", region=True)
    card, = phone_drafts.handle(store, dict(ctx, action="trial_list"))["items"]
    lead, = card["sightings"]
    return key, dict(epoch=ctx["epoch"], revision=0, account_id="demo", action="release",
                     published_day=day, url=lead["url"], sighting_revision=card["revision"])


def stage(action, source):
    root = Path.cwd()
    enforce(root.name.startswith("operations-trial-lead-") and Path(os.environ["HERMES_HOME"]) == root / "home/profile",
            "只允许在隔离目录演练")
    sys.addaudithook(offline)
    import plugins
    if action == "rollback":
        plugins.__path__.insert(0, str(source / "plugins"))
    from plugins.operations import platform_trials, trial_reports, workspaces

    for module in (platform_trials, trial_reports, workspaces):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "试稿模块版本不符")
    store = workspaces.Workspaces().store()
    enforce(store.workspace.root.is_relative_to(root), "业务目录未隔离")
    choice = root / "choice.json"
    if action == "prepare":
        choice.write_text(json.dumps(prepare(store)))
        return
    key, fields = json.loads(choice.read_text())
    draft, = platform_trials.drafts(store)
    enforce(draft["handoff"] and not draft["publication_url"], "待核对交接丢失")
    if action == "rollback":
        try:
            platform_trials.record(store, key, fields)
        except ValueError as exc:
            enforce(str(exc) == trial_reports.CHANGED, "旧版因无关错误失败")
        else:
            raise RuntimeError("旧版跳过同文线索核对，错误登记")
        enforce(not store.objects("platform_receipt"), "旧版写入了登记")
    else:
        saved = platform_trials.record(store, key, fields)
        enforce(saved["after_handoff"] and saved["url"] == fields["url"] and len(store.objects("platform_receipt")) == 1,
                "新版未能核对并保存唯一登记")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "演练产生了外发动作")


def run(root, app):
    env = isolated_profile(root)
    current = interpreter(None, None, env)
    previous = interpreter(app, PREVIEW, env) if app else archived_plugin(root, current, PREVIEW)
    for action, (python, source, env) in (("prepare", current), ("rollback", previous), ("confirm", current)):
        subprocess.run([*python, "-B", str(Path(__file__).resolve()), action, str(source)], cwd=root, env=env,
                       check=True, timeout=60)
    print("包内后台" if app else "归档插件", "拒绝未核对的同文网址，回到新版登记一次，无外发命令")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"prepare", "rollback", "confirm"}:
        stage(sys.argv[1], Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("--legacy-app", type=Path)
        options = parser.parse_args()
        with TemporaryDirectory(prefix="operations-trial-lead-") as folder:
            run(Path(folder).resolve(), options.legacy_app)

"""Run the installed renderer's search and article lesson in an isolated Mac application."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline


def run(root, args):
    env = isolated_profile(root)
    commit = build_commit(args.app, args.built_from)
    python, repo, variables = interpreter(args.app, commit, env)
    probe = [*python, "-B", Path(__file__).resolve(), "--probe", repo]
    window = [args.desktop_node.resolve(strict=True), Path(__file__).with_name("package-window.mjs").resolve(),
              args.app.resolve(strict=True), commit, "return", "--lesson-site"]
    if args.drift:
        window.append("--drift")
    if args.loading:
        window.append("--loading")
        (root / "test-loading").touch()
    if args.trial:
        window.append("--check-trial")
        (root / "test-trial").touch()
    if args.collection_articles:
        window.append("--collection-articles")
        (root / "test-collection").touch()
    subprocess.run([*probe, "setup"], cwd=root, env=variables, timeout=90, check=True)
    try:
        subprocess.run(window, cwd=root, env=env, timeout=310, check=True)
    except subprocess.CalledProcessError:
        subprocess.run([*probe, "diagnose"], cwd=root, env=variables, timeout=90, check=True)
        raise
    subprocess.run([*probe, "drift" if args.drift else "verify"], cwd=root, env=variables, timeout=90, check=True)


def verify_restore(store, item):
    from plugins.operations import search_lesson_versions

    enforce(item["version"] == 3 and item["restored_from"] == 1 and item["passes"] == 0,
            "回退不应恢复搜索权限")
    enforce(not item.get("quality") and not item.get("article"), "旧版统计或正文授权被带入新规则")
    with store.connection() as db:
        key = (store.scope["id"], store.scope["account"], item["site"])
        changed, original = search_lesson_versions.history(db, key)
    enforce(changed["rule"]["layout"] == "region-article" and changed["passes"] == 0, "改版记录丢失")
    enforce(original["blocked"] == "layout" and original["rule"] == item["template"]["rule"],
            "恢复的步骤与原规则不符")
    enforce(original["quality"]["search"]["failed"] == 1, "版式变化未保留")
    return original["quality"]["trial"]


def inspect(repo, stage):
    from plugins.operations import search_lessons, workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(repo), "未使用包内插件")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(Path.cwd()), "未使用演练配置")
    if stage == "diagnose":
        with directory.connection() as db:
            print("readiness", [tuple(row) for row in db.execute(
                "SELECT generation,ready,round(unixepoch()-seen) FROM read_endpoints")])
            print("leases", db.execute("SELECT count(*) FROM account_leases").fetchone()[0])
        diagnose(directory.store())
        return
    store = directory.store()
    collection = Path("test-collection").exists()
    detail = "/ja/community/posts/public" if collection else "/ja/post/public"
    if stage == "setup":
        Path("lesson-directory").write_text(str(directory.path.relative_to(Path.cwd())))
        version, policy = store.policy()
        policy.update(enabled=True, paused=False, goal="核对一次网页入库", topic="公开教学演练")
        policy["modules"]["research"] = True
        if Path("test-trial").exists():
            policy["modules"]["content"] = True
        store.configure(policy, version)
        if Path("test-trial").exists():
            from trial_web import seed
            midnight = seed(store, "https://classroom.invalid", detail)
            Path("trial-midnight").write_text(midnight)
            Path("lesson-topic").write_text(str(store.path.relative_to(Path.cwd())))
        return
    item, = search_lessons.catalog(store)["items"]
    if stage == "drift":
        trial = verify_restore(store, item)
    else:
        enforce(item["passes"] == item["article"]["passes"] == 2, "搜索或正文未完成独立验证")
        trial = item["quality"]["trial"]
    count = 5 if Path("test-loading").exists() else 4
    enforce([trial[k] for k in ("started", "success", "failed", "same_results", "no_results", "running")]
            == [count, 2, count - 2, 1, 1, 0], "试跑计数不符")
    expected = dict(path="/ja/community/posts/find", layout="posts-list", parameter="q") if collection else (
        dict(path="/ja/find", layout="region-list", parameter="q"))
    enforce(item["template"]["rule"] == expected, "识别范围不符")
    record, = store.objects("source")
    enforce(record["url"] == "https://classroom.invalid" + detail and record["title"] == "公开资料 public"
            and record["text"] == "本机模拟文章，用于核对在手机和网页共享信息之前的确认步骤。", "保存了错误的原文")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.account_leases WHERE command_id LIKE 'lesson-%'").fetchone(),
                "教学已结束但仍持有搜索许可")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1,
                "正文扣费次数不符")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(), "产生外部动作")
        enforce(not db.execute("SELECT 1 FROM commands WHERE kind!='account'").fetchone(), "生成额外命令")
    if Path("test-trial").exists():
        verify_attribution(store)
    print(f"packaged storage verified: {count} trials, two passes, one source, one charge, no write permit")


def verify_attribution(store):
    from plugins.operations import operator_memory, platform_trials
    from plugins.operations.planning.readings import readings

    row, = platform_trials.drafts(store)
    result = row["web_check"]
    enforce(result["state"] == "same" and result["byline"] == {"author": "same", "day": "same"}
            and not result.get("disputes"), "重新核对后仍有未解决差异")
    with store.connection() as db:
        sample, = readings(db, row["day"])
        enforce(sample["value"] == 7, "复核后未恢复原始读数")
    with store.workspace.connection() as db:
        week, = operator_memory.records(db, store.scope["business_id"], "weekly")
        enforce(week["superseded"] and week["judgment"] == "试稿收藏", "旧判断缺失或已被错误恢复")
    print("independent receipt: author and day matched, one reading, old weekly evidence retired")


def diagnose(store):
    from plugins.operations import article_lessons
    with store.connection() as db:
        for row in db.execute("SELECT data FROM directory.search_lessons"):
            lesson = json.loads(row[0])
            recent = lesson.get("recent")
            if recent:
                prior = recent["scope"]
                current = article_lessons.scope_stamp(store, db, prior[0])
                print("scope changed", [name for name, old, new in zip(
                    ("session", "policy", "binding", "login", "phone"), prior, current, strict=True) if old != new])
            print("search passes", lesson.get("passes"), "recent present", bool(recent),
                  "article passes", lesson.get("article", {}).get("passes"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        enforce(Path.cwd().name.startswith("operations-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home"
                and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile", "仅限隔离演练")
        sys.addaudithook(offline)
        inspect(Path(sys.argv[2]), sys.argv[3])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--built-from")
        parser.add_argument("--desktop-node", type=Path, required=True)
        parser.add_argument("--drift", action="store_true", help="Exercise layout drift, rule replacement and rollback")
        parser.add_argument("--collection-articles", action="store_true", help="Choose posts from a nested public search")
        parser.add_argument("--loading", action="store_true", help="Verify a stuck result and a delayed replacement")
        parser.add_argument("--trial", action="store_true", help="Compare synthetic trial text, author and date in the packaged webview")
        with TemporaryDirectory(prefix="operations-upgrade-") as folder:
            run(Path(folder).resolve(), parser.parse_args())

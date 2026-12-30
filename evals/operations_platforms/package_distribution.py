"""Run the desktop distribution dialog and its own webview worker against intercepted pages."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from distribution_sample import seed
from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline


def probe(repo, stage):
    from plugins.operations import (
        login_status,
        site_history,
        workspace_broker,
        workspaces,
    )

    enforce(Path(workspaces.__file__).resolve().is_relative_to(repo), "未使用指定插件")
    directory = workspaces.Workspaces()
    enforce(directory.root.resolve().is_relative_to(Path.cwd()), "未使用演练配置")
    store = directory.store()
    ids = Path("distribution-sites.json")
    if stage == "setup":
        site, _ = seed(store)
        accounts = {
            site: "reader",
            "weibo": "123",
            "bilibili": "123",
            "wechat": "gh_a123456789ab",
            "douyin": "author",
            "zhihu": "author",
        }
        ids.write_text(json.dumps(accounts))
        workspace_broker.poll(directory, store.scope["account"], "fixture", False)
        for platform, account in accounts.items():
            login_status.observe(
                store,
                dict(
                    worker="fixture",
                    platform=platform,
                    state="logged_in",
                    account_id=account,
                ),
            )
        return
    rows = site_history.listing(store)["items"]
    with store.connection() as db:
        counts = dict(
            permits=db.execute("SELECT count(*) FROM write_permits").fetchone()[0],
            charges=db.execute(
                "SELECT count(*) FROM directory.charges WHERE kind='publish'"
            ).fetchone()[0],
            samples=db.execute(
                "SELECT count(*) FROM objects WHERE kind='metric'"
            ).fetchone()[0],
        )
        if stage == "diagnose":
            print(
                "任务",
                [tuple(row) for row in db.execute("SELECT kind,state FROM commands")],
            )
            print(
                "回执",
                [(row["site"], row["state"], row.get("detail")) for row in rows],
                counts,
            )
            return
    enforce(
        len(rows) == 6
        and {r["site"]: r["account_id"] for r in rows} == json.loads(ids.read_text()),
        "发布账号不符",
    )
    enforce(
        all(
            row["state"] == "published" and row["counts"]["likes"] == 8 for row in rows
        ),
        "回执或计数不符",
    )
    enforce(
        counts == dict(permits=12, charges=6, samples=6), "许可、扣额或采样次数不符"
    )
    print("六站数据库核对通过", counts)
    if stage == "feedback":
        from plugins.operations import topic_feedback

        references, notes = topic_feedback.attach(store, [], [])
        enforce(
            len(references) == 1 and notes == [{"title": "春茶", "platform": "微博", "next_topic": "换个角度"}],
            "使用了错误站点的反馈或未到观察期的计数",
        )
        print("分站选题反馈与缺少 24 小时采样时跳过自动调整均通过")


def run(root, args):
    env = isolated_profile(root)
    commit = build_commit(args.app, args.built_from)
    python, repo, variables = interpreter(args.app, commit, env)
    reader = [*python, "-B", Path(__file__).resolve(), "--probe", repo]
    window = [
        args.desktop_node.resolve(strict=True),
        Path(__file__).with_name("package-window.mjs").resolve(),
        args.app.resolve(strict=True),
        commit,
        "return",
        "--distribution",
        args.ffmpeg.resolve(strict=True),
    ]
    if args.feedback:
        window.append("--feedback")
    subprocess.run([*reader, "setup"], cwd=root, env=variables, timeout=90, check=True)
    try:
        subprocess.run(window, cwd=root, env=env, timeout=450, check=True)
    except subprocess.CalledProcessError:
        subprocess.run(
            [*reader, "diagnose"], cwd=root, env=variables, timeout=90, check=True
        )
        raise
    stage = "feedback" if args.feedback else "verify"
    subprocess.run([*reader, stage], cwd=root, env=variables, timeout=90, check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        enforce(
            Path.cwd().name.startswith("operations-upgrade-")
            and Path(os.environ["HOME"]) == Path.cwd() / "home"
            and Path(os.environ["HERMES_HOME"]) == Path.cwd() / "home/profile",
            "仅限隔离演练",
        )
        sys.addaudithook(offline)
        probe(Path(sys.argv[2]), sys.argv[3])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--built-from", required=True)
        parser.add_argument("--desktop-node", type=Path, required=True)
        parser.add_argument("--ffmpeg", type=Path, required=True)
        parser.add_argument("--feedback", action="store_true", help="核对跨站选题反馈和原站分发记录")
        with TemporaryDirectory(prefix="operations-upgrade-") as tmp:
            run(Path(tmp).resolve(), parser.parse_args())

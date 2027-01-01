"""Exercise a synthetic writing workbook with real package runtimes, without a model or login."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid

from package_upgrade import build_commit, enforce, interpreter, isolated_profile
from upgrade_probe import offline

TRANSFER = ("seed", "export", "legacy-read", "rollback", "review", "repeat")

PLATFORM = "zhihu"
SCENE = "经验分享"
RULE = "先写清楚采访地点"
NOTE = "用一句话交代背景"


def action(store, name, **values):
    from plugins.operations.training import book, service

    page = book.catalog(store, PLATFORM)
    return service.mutate(store, dict(scope=page["scope"], stamp=page["stamp"], platform=PLATFORM,
                                      request_id=uuid.uuid4().hex, action=name, **values))


def seed(store):
    from plugins.operations import recycle
    from plugins.operations.training import book, coach, materials

    action(store, "rule", decision="add", scene=SCENE, text=RULE)
    source = store.put("source", {"title": "访谈记录", "text": "窗台有一盆花。"})
    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data, current, _, _ = book.load(store, db, PLATFORM, version, policy)
        for index in range(3):
            title = f"走访记录{index + 1}"
            links = materials.link(db, policy, [source]) if index == 2 else {}
            item = book.create(data, title, SCENE, links)
            row = book.append(item, title, f"街角的第{index + 1}家店。", "录入")
            coach.correction(row, item, dict(score=4, note=NOTE, range="当前场景", explicit=index == 2))
            # Fixed prior review records, never a live generation or a user score.
            coach.learn(data, row, {"summary": "合成演练记录", "signals": ["精简"]})
        book.save(db, data, current)
    action(store, "rule", decision="pause", paused=True)
    body = dict(kind="materials", material="source", ids=[source], block=False,
                business_id=store.scope["business_id"], topic_id=store.scope["id"])
    preview = recycle.change(store.workspace, {**body, "action": "preview"})
    deleted = recycle.change(store.workspace, {**body, "action": "delete", "ticket": preview["ticket"]})
    return {"record": deleted["id"], "linked": row["id"]}


def inputs(store):
    from plugins.operations import writing_preferences as prefs
    from plugins.operations.training import book, coach

    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN")
        data, current, _, _ = book.load(store, db, PLATFORM, version, policy)
        _, context = coach.inputs(db, store, data, current, {
            "action": "generate", "platform": PLATFORM, "scene": SCENE, "seed": "如何走访",
        }, policy)
    trial = prefs.snapshot(store, policy, PLATFORM, text="如何走访")
    enforce(not prefs.snapshot(store, policy, "weibo", text="如何走访").get("training_rules"), "跨平台混入训练规则")
    return [rule["写法"] for rule in context["训练记忆"]], [rule["写法"] for rule in trial.get("training_rules", [])]


def check(store, stage, state):
    from plugins.operations import recycle
    from plugins.operations.training import book, memory

    page = book.catalog(store, PLATFORM)
    enforce(len(page["sessions"]) == 3, "历史练习丢失或重复")
    signal = memory.RULES["精简"]
    if stage == "upgrade":
        enforce(page.get("unavailable_reviews") == [state["linked"]], "没有标出失效依据")
        enforce(inputs(store) == ([RULE], [RULE]), "暂停期间仍使用候选或失效意见")
        action(store, "rule", decision="pause", paused=False)
        exercise, trial = inputs(store)
        enforce(exercise == [RULE, signal] and trial == [RULE], "资料缺失时未降为候选")
        recycle.change(store.workspace, {"action": "restore", "id": state["record"]})
    if stage in ("upgrade", "rollback"):
        for values in inputs(store):
            enforce(sorted(values) == sorted([RULE, NOTE, signal]), "恢复原资料后写作要求不一致")
    if stage == "return":
        action(store, "withdraw", version_id=state["linked"])
        enforce(inputs(store) == ([RULE, signal], [RULE]), "撤回批改后旧要求仍然生效")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "训练产生外部动作")
        enforce(not db.execute("SELECT 1 FROM objects WHERE kind IN ('content','content_release')").fetchone(),
                "训练创建审核稿或排期")


def probe(stage, source, state):
    root = Path.cwd().resolve()
    enforce(root.name.startswith("ops-training-") and Path(os.environ["HERMES_HOME"]).is_relative_to(root),
            "仅使用临时业务")
    sys.addaudithook(offline)
    from plugins.operations import portable, workspaces, writing_preferences
    from plugins.operations.training import book, coach, memory

    for module in (workspaces, writing_preferences, book, coach, memory, portable):
        enforce(Path(module.__file__).resolve().is_relative_to(source), "运行时加载了包外代码")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(root), "业务目录超出隔离环境")
    if state.get("transfer"):
        import local_training_transfer
        if stage in ("seed", "export"):
            local_training_transfer.archives(stage, directory.store(), root, state)
        else:
            local_training_transfer.inspect(stage, directory, root, state)
        return state
    store = directory.store()
    if state.get("scenario"):
        import local_edit_history
        import local_training_copies
        import local_writing_references
        scenarios = {"references": local_writing_references, "copies": local_training_copies,
                     "ordinary_edits": local_edit_history}
        return scenarios[state["scenario"]].check(stage, store, state)
    if stage == "seed":
        return seed(store)
    check(store, stage, state)
    return state


def run(args):
    current = args.app.resolve(strict=True), build_commit(args.app, args.built_from)
    old = args.legacy_app.resolve(strict=True), build_commit(args.legacy_app, args.legacy_from)
    with TemporaryDirectory(prefix="ops-training-") as folder:
        root = Path(folder).resolve()
        env = isolated_profile(root)
        state = {"scenario": args.scenario, "transfer": args.transfer}
        stages = TRANSFER if args.transfer else ("seed", "upgrade", "rollback", "return")
        for stage in stages:
            app, commit = old if stage in ("seed", "rollback") else current
            if args.transfer and stage not in ("seed", "export"):
                isolated = root / stage
                isolated.mkdir()
                env = isolated_profile(isolated)
            python, source, variables = interpreter(app, commit, env)
            result = subprocess.run([*python, "-B", Path(__file__).resolve(), "--probe", stage, source],
                                    input=json.dumps(state), env=variables, cwd=root, text=True, check=True,
                                    stdout=subprocess.PIPE, timeout=90)
            state = json.loads(result.stdout)
            print(stage, commit[:10], "local writing guidance verified", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--probe":
        print(json.dumps(probe(sys.argv[2], Path(sys.argv[3]).resolve(), json.load(sys.stdin))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--built-from", required=True)
        parser.add_argument("--legacy-app", type=Path, required=True)
        parser.add_argument("--legacy-from", required=True)
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--ordinary-edits", dest="scenario", action="store_const", const="ordinary_edits",
                          help="使用合成普通稿件核对改稿计票和暂停记录")
        mode.add_argument("--transfer", action="store_true", help="核对旧包导入、逐条启用及再次迁移时的写作记忆")
        mode.add_argument("--references", dest="scenario", action="store_const", const="references",
                          help="核对作品范文、评分与原资料失效后的撤回")
        mode.add_argument("--copies", dest="scenario", action="store_const", const="copies",
                          help="核对换标题的同文副本、范文选取与撤销后重新计票")
        run(parser.parse_args())

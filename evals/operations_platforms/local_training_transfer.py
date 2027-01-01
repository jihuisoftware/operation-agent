"""Check training archives between two desktop packages, using only isolated profiles."""
from zipfile import ZipFile

from local_training_upgrade import PLATFORM, RULE, SCENE, action, inputs, seed
from package_upgrade import enforce

OTHER = "现场记录按时间写"


def archives(stage, store, root, state):
    from plugins.operations import portable

    if stage == "seed":
        seed(store)
        action(store, "rule", decision="add", text=OTHER, scene=SCENE)
        state.update(business=store.scope["business_id"], topic=store.scope["id"])
    path = root / ("old.zip" if stage == "seed" else "fresh.zip")
    portable.export_business(store.workspace, state["business"], path)
    with ZipFile(path) as archive:
        manifest = portable.inspect(archive)
    topic, = manifest["topics"]
    transfer, = [row for row in topic["objects"] if row["kind"] == "training_archive"]
    texts = [row["text"] for row in transfer["data"]["rules"]]
    enforce("窗台有一盆花" not in str(transfer) and "走访记录" not in str(transfer), "携带了训练原文")
    if stage == "export":
        enforce(sorted(texts) == sorted([RULE, OTHER]), "导出时仍使用失效的缓存写法")
    else:
        state["legacy"] = sorted(set(texts))


def inspect(stage, directory, root, state):
    from plugins.operations import portable
    from plugins.operations.training import book

    path = {"legacy-read": "old.zip", "repeat": "repeat.zip"}.get(stage, "fresh.zip")
    result = portable.restore(directory, root / path)
    enforce(result["paused"] and not result["pending"], "导入恢复了执行权限或任务")
    business, topic = state["business"], state["topic"]
    store = directory.store(business, topic)
    page = book.catalog(store, PLATFORM)
    rules = page["rules"]
    expected = state["legacy"] if stage == "legacy-read" else [RULE, OTHER]
    enforce(sorted(rule["text"] for rule in rules) == sorted(expected), "规则重复或遗漏")
    enforce(not page["sessions"] and all(rule["state"] == "已停用" for rule in rules), "训练内容或写法自动恢复")
    enforce(inputs(store) == ([], []) and not book.catalog(store, "weibo")["rules"], "导入后跨平台混入写法")
    if stage != "rollback":
        enforce(all(rule.get("pending_review") for rule in rules), "缺少迁入待核对标记")
    if stage == "review":
        directory.update_state("businesses", business, "resume")
        store = directory.store(business, topic)
        entry, = (rule for rule in book.catalog(store, PLATFORM)["rules"] if rule["text"] == RULE)
        action(store, "rule", decision="on", rule=entry["id"], basis=entry["basis"])
        enforce(inputs(store) == ([RULE], [RULE]), "未逐条核对写作要求")
        action(store, "retain", days=90)
        portable.export_business(directory, business, root / "repeat.zip")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "产生外部动作")
        enforce(not db.execute("SELECT 1 FROM objects WHERE kind IN ('content','content_release')").fetchone(),
                "写作记忆产生审核稿或排期")

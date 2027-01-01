"""Old and new topic planners share one isolated daily workspace. No external model or publication."""
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "638a731a4468942000880ff83dd8aca20b9fae88"


def plan(store, data, rows):
    from plugins.operations import topics

    version, policy = store.policy()
    with patch.object(topics, "generate", return_value={"topics": rows}):
        topics.generate_topics(store, policy, data["day"], version, force=True)
    return topics.catalog(store)


def original(store, data):
    from pytest import MonkeyPatch

    from plugins.operations import daily_tasks
    from tests.plugins.test_operations_creative_brief import configure
    from tests.plugins.test_operations_creative_training import seed
    from tests.plugins.test_operations_topic_value import idea

    with MonkeyPatch.context() as changes:
        _, _, data["day"] = seed(store, changes)
    configure(store, "auto")
    before = plan(store, data, [idea("旧版问题", None)])
    data["old"] = before["brief_id"]
    enforce(daily_tasks.choose_topic(store, store.policy()[1], data["day"])["title"] == "旧版问题", "缺少旧版对照")


def upgrade(store, data):
    from plugins.operations import daily_tasks, topics
    from tests.plugins.test_operations_topic_value import idea

    old = topics.catalog(store)
    enforce(old["brief_id"] == data["old"] and old["candidates"][0]["title"] == "旧版问题", "旧卡丢失")
    enforce(not daily_tasks.choose_topic(store, store.policy()[1], data["day"]), "未判断的旧卡被自动选用")
    current = plan(store, data, [idea("高分存疑", None), idea("可恢复题", "本轮跳过"), idea("具体问题", points=3)])
    data["brief"] = current["brief_id"]


def previous(store, data):
    from plugins.operations import daily_tasks, topics

    current = topics.catalog(store)
    enforce(current["brief_id"] == data["brief"] and len(current["candidates"]) == 3, "旧版不能回读新卡")
    _, brief = topics.catalog_snapshot(store, None, data["day"])
    policy = store.policy()[1]
    enforce(daily_tasks.choose_topic(store, policy, data["day"])["title"] == "具体问题", "旧版误选高分待定题")
    enforce(not topics.writing_choice(store, policy, data["day"], current, brief, {"具体问题"}), "旧版自动恢复跳过题")


def keep(store, data):
    from plugins.operations import topics

    menu = topics.catalog(store)
    index = next(i for i, row in enumerate(menu["candidates"]) if row["title"] == "可恢复题")
    chosen = topics.select(store, dict(candidate_index=index, brief_id=data["brief"], version=menu["version"],
                          creative_stamp=menu["creative_stamp"], creative=dict(focus="共用一个食盆时如何区分食量")))
    enforce(chosen["creative_brief"]["sharing"]["kept"], "没有保存用户明确选择")
    data["selection"] = chosen["id"]


def verify(store, data):
    from plugins.operations import topics

    current = topics.production_topic(store, store.policy()[1], data["day"])
    enforce(current["id"] == data["selection"] and current["title"] == "可恢复题", "手选题被替换")
    enforce(not store.objects("content") and not store.objects("content_release"), "选题触发了成稿或排期")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "出现外部操作或许可")


def stage(store, operation, data):
    operations = dict(original=original, upgrade=upgrade, previous=previous, keep=keep, older=verify, current=verify)
    operations[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-topic-value-", BASE, "topics",
           dict(original="legacy", upgrade="active", previous="legacy", keep="active", older="legacy", current="active"),
           stage)

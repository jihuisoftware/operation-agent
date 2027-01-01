"""Read old creative planning receipts without inventing output or duplicating the user's brief."""
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "923d642f524a69e7b8867959be57067e7e7269cb"


def output(store, run):
    from plugins.operations import run_receipts

    return run_receipts.read(store, run)["run"]["output"]


def plan(store, data, label):
    from plugins.operations import topics
    from tests.plugins.test_operations_topic_value import idea

    version, policy = store.policy()
    run = store.start_run(data["day"], "topics", "manual:" + label, version)
    with patch.object(topics, "generate", return_value={"topics": [
        idea("怎么分辨食量"), idea("需要再想一下", "待本人判断"), idea("旧话题", "本轮跳过")
    ]}) as model:
        detail = topics.generate_topics(store, policy, data["day"], version)
    enforce(model.call_count == int(label == "original"), "选题不应再次请求模型")
    store.finish_run(run, "completed", detail)
    data[label] = run
    return topics.catalog(store)


def old(store, data):
    from pytest import MonkeyPatch

    from tests.plugins.test_operations_creative_brief import configure
    from tests.plugins.test_operations_creative_training import seed

    with MonkeyPatch.context() as changes:
        _, _, data["day"] = seed(store, changes)
    configure(store, "auto")
    menu = plan(store, data, "original")
    data["brief"] = menu["brief_id"]
    enforce(output(store, data["original"]) is None, "缺少未记录创作产出的旧版对照")


def upgraded(store, data):
    from plugins.operations import topics

    menu = plan(store, data, "replay")
    enforce(menu["brief_id"] == data["brief"] and len(store.objects("brief")) == 1, "复用不应生成新批次")
    enforce(output(store, data["original"]) is None, "升级时改写了历史回执")
    data["saved"] = output(store, data["replay"])
    counts = data["saved"]["counts"]
    enforce(counts["writable"] == counts["needs_judgment"] == counts["skipped"] == 1, "创作分类丢失")
    enforce(counts["reused"] == counts["candidates"] == 3, "复用计数有误")
    chosen = topics.select(store, dict(version=menu["version"], brief_id=menu["brief_id"], candidate_index=1,
                          creative_stamp=menu["creative_stamp"], creative=dict(focus="两只共用食盆如何分辨食量")))
    data["chosen"] = chosen["id"]


def check(store, data):
    from plugins.operations import topics

    enforce(topics.catalog(store)["selected"]["id"] == data["chosen"], "改变了已锁定的手选题")
    enforce(output(store, data["replay"]) == data["saved"], "回退或手选改变了原统计")
    enforce(output(store, data["original"]) is None, "旧版缺失的产出不应补算")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "只读核对产生外部动作")


def stage(store, operation, data):
    dict(old=old, upgraded=upgraded, rollback=check, verify=check)[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-creative-receipts-", BASE, "run_outputs",
           dict(old="legacy", upgraded="active", rollback="legacy", verify="active"), stage)

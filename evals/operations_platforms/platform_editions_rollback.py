"""A source edited by an older plugin must not revive platform advice after upgrade."""
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "5022ab7cb19737891c999e6e2aba5bcdf5a92101"
STAGES = dict(original="legacy", upgrade="active", replace="legacy", refresh="active", restore="legacy", reopen="active")


def study(store, day, expected, conclusion):
    from plugins.operations import collection, model, platform_discovery
    from tests.plugins.test_operations_platform_editions import candidate, response

    store.daily_slot = "operator:platform_study:" + candidate(store)["id"]

    def generate(_store, _policy, _day, _prompt, data):
        enforce(not data["previous_findings"] and not data["previous_summary"], "过期观察进入研读输入")
        enforce(data["sources"][0]["text"] == expected, "送入研读的正文版本不符")
        return response(conclusion)

    with patch.object(collection, "collect", return_value=None), patch.object(model, "generate", side_effect=generate):
        platform_discovery.research(store, store.policy()[1], day)


def stage(store, operation, data):
    from tests.plugins.test_operations_platform_editions import FIRST, LATER, OLD, candidate, learned, replace, setup

    edits = {"replace": (LATER,), "restore": (FIRST, LATER)}
    if operation in edits:
        for body in edits[operation]:
            replace(store, body)
    elif operation == "original":
        _, data["day"] = setup(store)
        study(store, data["day"], FIRST, OLD)
        data["revision"] = candidate(store)["revision"]
    elif operation == "upgrade":
        enforce(learned(store, store.policy()[1]) == [OLD], "升级丢失未改变的历史观察")
    else:
        policy = store.policy()[1]
        row = candidate(store)
        enforce(row.get("research_stale") and not row.get("summary") and not row.get("findings"),
                "旧版换文后仍然展示过期结论")
        enforce(row["revision"] == data["revision"] and row["status"] == "candidate", "改变原平台决定")
        enforce(not learned(store, policy), "过期观察进入创作推荐")
        if operation == "refresh":
            study(store, data["day"], LATER, LATER)
            updated = candidate(store)
            enforce(learned(store, policy) == [LATER] and updated["summary"] == LATER, "新研读未正确恢复")
            data["revision"] = updated["revision"]
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "演练出现扣额、写入许可或外部任务")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-platform-editions-", BASE, "platform_discovery", STAGES, stage)

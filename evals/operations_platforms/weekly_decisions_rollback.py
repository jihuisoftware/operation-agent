"""Exercise a v0.3 planner that does not understand retirement flags, on either side of withdrawal."""
from datetime import date, timedelta
import json

from decision_pair import seed, task
from metric_rollback import point
from package_upgrade import enforce
from version_steps import replay

BASE = "1992246c0c7014377bc097153f0225288217bcbb"
ADVICE = "原先建议增加新品专栏"
EARLIER = "更早建议减少新品专栏"


def prepare(store, data):
    from plugins.operations import operator_experiments
    from plugins.operations.dashboard import operator_api
    from plugins.operations.planning.readings import readings

    data.update(seed(store))
    today = data["day"]
    previous = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    for day, advice in ((previous, EARLIER), (today, ADVICE)):
        refs = [point(store, day, f"{day}-{i}", f"post-{day}-{i}", 10, i) for i in range(8)]
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            operator_experiments.weekly(store, db, day, readings(db, day), {
                "judgment": "观察" + advice, "next_action": advice,
                "reconsider_if": "条件" + advice, "metric_ids": refs,
            })
    card, = operator_api.overview()["weekly"]
    data["key"] = card["id"]
    data["body"] = dict(target_topic=store.scope["id"], epoch=store.scope["run_epoch"],
                        revision=card["withdrawal_key"])
    enforce(card["evidence_count"] == 8, "周判断的依据不完整")


def old_input(store, data, *, withdrawn):
    from unittest.mock import patch
    from plugins.operations import model, operator_research

    observed = []

    def capture(_store, _policy, _day, _instruction, values):
        observed.append(values["weekly_direction"])
        return {}

    with patch.object(model, "generate", capture):
        operator_research.decision_pass(store, store.policy()[1], data["day"], initial=True)
    row, = observed
    enforce(row["id"] == data["key"] and EARLIER not in str(row), "回退后更早的建议重新启用")
    if withdrawn:
        enforce(ADVICE not in str(row) and not row["next_action"] and not row["evidence"], "旧版仍能读取撤回决定")
    else:
        enforce(row["next_action"] == ADVICE, "旧版未读取到撤回前的判断")


def revoke(store, data):
    from plugins.operations.dashboard import operator_api

    data["receipt"] = operator_api.withdraw_weekly(data["key"], data["body"])
    enforce(data["receipt"]["withdrawn_at"], "未保存撤回时间")


def verify(store, data):
    from pytest import MonkeyPatch
    from plugins.operations import operator_research
    from plugins.operations.dashboard import operator_api
    from tests.plugins.operations_support import record_agent_requests
    from tests.plugins.test_operations_decision_agent import TOOLS

    enforce(operator_api.withdraw_weekly(data["key"], data["body"]) == data["receipt"], "重复撤回改动了原记录")
    history = operator_api.weekly_evidence(data["key"], data["body"]["target_topic"])
    enforce([m["value"] for m in history["items"]] == list(range(8)), "缺少原始引用")
    with MonkeyPatch.context() as patch:
        wire = record_agent_requests(patch, lambda _: {}, expected_tools=TOOLS)
        operator_research.study(store, store.policy()[1], data["day"])
    enforce(len(wire) == 1 and "weekly_direction" not in json.loads(wire[0][-1]["content"]), "新会话仍然采用旧判断")
    enforce(task(store, data["day"]) == data["task"], "改动了已登记的任务")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions").fetchone(), "产生外部动作")
        enforce(not db.execute("SELECT 1 FROM commands").fetchone(), "产生网页命令")
        enforce(not db.execute("SELECT 1 FROM write_permits").fetchone(), "产生写入许可")


def stage(store, operation, data):
    if operation in {"before", "after"}:
        old_input(store, data, withdrawn=operation == "after")
    else:
        {"prepare": prepare, "revoke": revoke, "verify": verify}[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-weekly-decisions-", BASE, "operator_research",
           dict(prepare="active", before="legacy", revoke="active", after="legacy", verify="active"), stage)

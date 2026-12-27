"""Paired offline decision sessions. Count actual sends and the committed task, not estimates."""

from contextlib import redirect_stdout
from datetime import UTC, datetime
from itertools import pairwise
import sys

from package_upgrade import enforce
from version_steps import paired

BASELINE = "95b6991ddc186352182f233aa757d5db0573270c"
TOOLS = {"ops_source_read", "ops_source_search", "ops_metric_compare", "ops_plan_feedback"}


def seed(store):
    from plugins.operations import operator_memory, operator_plan
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="路线咨询",
        goal="回答来店问题",
        work_start="00:00",
        work_end="23:59",
        timezone="UTC",
    )
    policy["modules"]["content"] = True
    store.configure(policy, version)
    now = datetime.now(UTC)
    day = local_day(policy, now)
    list(operator_plan.scheduled(store, store.policy()[1], now, [(day, "topics", "daily:topics")]))
    store.put(
        "source",
        dict(
            day=day,
            title="来店指引",
            text="东门靠近地铁站",
            url="https://guide.invalid/route",
            scope_topic=policy["topic"],
        ),
        "route",
    )
    choice = operator_memory.observation(store, "长期偏好", "先说明地铁出口", [], "", (), "choice")
    choice["status"] = "adopted"
    with store.connection() as db:
        operator_memory.save(db, store.scope["business_id"], "experience", choice)
    return {"day": day, "task": task(store, day)}


def task(store, day):
    from plugins.operations.operator_plan import snapshot

    (row,) = [
        r
        for r in snapshot(store.workspace, store.scope["business_id"], day)["tasks"]
        if r["stage"] == "topics"
    ]
    return {field: row[field] for field in ("id", "instruction", "revision", "status")}


def exercise(store, sample, scenario):
    from pytest import MonkeyPatch
    from plugins.operations import operating_goals, operator_memory, operator_research, run_receipts
    from plugins.operations.outcomes import StageSkipped
    from tests.plugins.operations_support import record_agent_requests

    version, policy = store.policy()
    day = sample["day"]
    run = store.start_run(day, "replan", "operator:" + scenario, version)
    original = task(store, day)
    enforce(original == sample["task"], "前一轮意外改变待办")
    epoch = store.scope["run_epoch"]

    def respond(data):
        if "tasks" in data:
            if scenario == "goal":
                operating_goals.revise(store, dict(epoch=epoch, revision=0, week="说明无障碍通道"))
            if scenario == "memory":
                enforce(data["business_experience"][0]["id"] == "choice", "缺少应核对的偏好")
            return "ops_source_search", {"query": "东门"}
        if len(sent) == 2 and scenario != "goal":
            if scenario == "memory":
                operator_memory.decide(
                    store, "experience", "choice", dict(epoch=epoch, revision=1, action="remove")
                )
            return "ops_source_read", {"id": "route", "query": "东门"}
        return {
            "plan": [
                dict(
                    id=original["id"],
                    instruction="说明东门路线",
                    reason="已有公开指引",
                    evidence_ids=["route"],
                    requires_review=False,
                )
            ]
        }

    with MonkeyPatch.context() as patch:
        sent = record_agent_requests(patch, respond, expected_tools=TOOLS)
        try:
            operator_research.replan(store, policy, day)
        except StageSkipped as exc:
            enforce(scenario != "stable", "未变化的计划应正常完成")
            store.finish_run(run, "skipped", str(exc))
        else:
            enforce(scenario == "stable", "失效建议仍被采用")
            store.finish_run(run, "completed")
    for first, second in pairwise(sent):
        enforce(second[: len(first)] == first, "会话前缀有变化")
    current = task(store, day)
    if scenario == "stable":
        enforce(current["instruction"] == "说明东门路线", "有效调整未写入")
    else:
        enforce(current == original, "旧建议改变了原任务")
    receipt = run_receipts.read(store, run)["run"]
    (turn,) = receipt["turns"]
    enforce(
        turn["usage"]["requests"] == len(sent) and turn["usage"]["followups"] == len(sent) - 1, "请求计数错误"
    )
    enforce(turn["usage"]["tokens"] == 30 * len(sent), "离线用量未完整入账")
    return {"requests": len(sent), "state": receipt["state"], "task": current, "outcome": turn["outcome"]}


def stage(store, operation, sample):
    if operation == "seed":
        return seed(store)
    # Only the version runner's JSON may go to stdout.
    with redirect_stdout(sys.stderr):
        results = {key: exercise(store, sample, key) for key in ("goal", "memory", "stable")}
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "产生了外部动作",
        )
    return results


def compare(before, after):
    for key, old_count, count in (("goal", 2, 1), ("memory", 3, 2), ("stable", 3, 3)):
        left, right = before[key], after[key]
        enforce(left["state"] == right["state"] and left["task"] == right["task"], "计划或处理结果不同")
        enforce(left["requests"] == old_count and right["requests"] == count, "调用次数不符")
        enforce(right["outcome"] == ("structured" if key == "stable" else "evidence_changed"), "回执原因不符")
        print(key, right["state"], "requests", old_count, "->", count)
    print("Local deterministic transport. No real billing or provider quality measured.")


if __name__ == "__main__":
    paired(__file__, "operations-decision-pair-", BASELINE, "planning.agent", stage, compare)

"""An interrupted trial must not use the weekly slot or survive as a duplicate on rollback."""
from datetime import UTC, datetime
from unittest.mock import patch

from package_upgrade import enforce
from platform_editions_rollback import study
from version_steps import replay

BASE = "e31ac0551eaa90000784801f769b71534119df70"
STAGES = dict(seed="legacy", withdraw="active", reread="legacy", save="active", rollback="legacy", reopen="active")


def seed(store, data):
    from tests.plugins.test_operations_platform_editions import FIRST, OLD, setup
    from tests.plugins.test_operations_trial_generation import start

    _, day = setup(store, "www.douyin.com")
    study(store, day, FIRST, OLD)
    row = start(store, day, "douyin")
    data.update(key=row["id"], revision=row["revision"], day=day)


def withdraw(store, data):
    from plugins.operations import model, operator_research
    from plugins.operations.outcomes import StageSkipped
    from tests.plugins.test_operations_platform_editions import OLD, replace
    from tests.plugins.test_operations_trial_generation import DRAFT

    def generate(_store, _policy, _day, _prompt, payload):
        enforce(payload["findings"][0]["text"] == OLD, "未引用原研读依据")
        replace(store)
        return DRAFT

    with patch.object(model, "generate", side_effect=generate) as calls:
        try:
            operator_research.trial(store, store.policy()[1], data["day"])
        except StageSkipped as exc:
            enforce("依据" in str(exc), "试稿停止原因不符")
        else:
            raise AssertionError("资料失效后仍保存了样稿")
        calls.assert_called_once()
    enforce(not store.objects("platform_draft"), "失效稿占用了试稿机会")


def reread(store, data):
    from tests.plugins.test_operations_platform_editions import LATER, candidate

    before = candidate(store)
    enforce(before["revision"] == data["revision"] and before["research_stale"], "停止试稿误改候选")
    study(store, data["day"], LATER, LATER)
    fresh = candidate(store)
    enforce(fresh["status"] == "trial" and fresh["revision"] == before["revision"] + 1, "新资料研读失败")
    data["revision"] = fresh["revision"]


def save(store, data):
    from plugins.operations import model, operator_plan, runtime
    from tests.plugins.test_operations_platform_editions import LATER
    from tests.plugins.test_operations_trial_generation import DRAFT

    version, policy = store.policy()
    day, slot = data["day"], store.daily_slot
    entry = (day, "trial", slot)
    enforce(list(operator_plan.scheduled(store, policy, datetime.now(UTC), [entry])) == [entry], "调度未选中试稿")
    run = store.start_run(day, "trial", slot, version)
    enforce(run and store.plan_task_id, "试稿任务没有归属")
    with patch.object(model, "generate", return_value=DRAFT) as calls:
        runtime._execute(store, policy, day, version, "trial", run)
        calls.assert_called_once()
        enforce(calls.call_args.args[4]["findings"][0]["text"] == LATER, "新样稿使用了旧版观察")
    draft, = store.objects("platform_draft")
    enforce(draft["run_id"] == run and draft["candidate_id"] == data["key"], "样稿与执行记录不符")
    data["draft"] = draft


def verify(store, data):
    from plugins.operations import model, operator_research
    from plugins.operations.outcomes import StageSkipped
    from plugins.operations.planning.trials import choose
    from tests.plugins.test_operations_platform_editions import candidate

    row = candidate(store)
    enforce(row["revision"] == data["revision"] and row["status"] == "trial", "试运营被意外改变")
    enforce(choose(store, data["day"], [row]) is None, "试稿次数未从原记录中恢复")
    with patch.object(model, "generate", side_effect=AssertionError("重复生成")) as calls:
        try:
            operator_research.trial(store, store.policy()[1], data["day"])
        except StageSkipped as exc:
            enforce("本周已试稿" in str(exc) or "任务归属" in str(exc), "旧任务因无关原因停止")
        else:
            raise AssertionError("重启后又接受了本周试稿")
        calls.assert_not_called()
    enforce(not store.start_run(data["day"], "trial", store.daily_slot, store.policy()[0]), "已完成任务再次领取成功")
    enforce(store.objects("platform_draft") == [data["draft"]], "回退后出现重复稿或覆盖原稿")
    with store.connection() as db:
        run = db.execute("SELECT state FROM runs WHERE id=?", (data["draft"]["run_id"],)).fetchone()
        enforce(run and run[0] == "completed", "已完成的试稿执行状态丢失")


def stage(store, operation, data):
    if "key" in data:
        store.daily_slot = "operator:trial:" + data["key"]
    actions = dict(seed=seed, withdraw=withdraw, reread=reread, save=save, rollback=verify, reopen=verify)
    actions[operation](store, data)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "试稿演练产生了外部动作、写入许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-generation-", BASE, "operator_research", STAGES, stage)

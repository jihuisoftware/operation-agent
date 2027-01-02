"""Keep old assignments reversible and preserve new task ownership through downgrade."""
from package_upgrade import enforce
from version_steps import replay

BASE = "09ad4e17718ce8c0f896f8079d338c5da54ee576"
STAGES = dict(original="legacy", inspect="active", withdraw="active", route="active",
              rollback="legacy", reopen="active")


def stage(store, operation, data):
    from plugins.operations.policy import local_day
    from tests.plugins import test_operations_trial_routing as routing

    day = local_day(store.policy()[1])
    if operation == "original":
        other = routing.candidate(store, day, "douyin", "人工发布")
        target = routing.candidate(store, day)
        routing.schedule(store, other)
        task, = routing.board(store)["tasks"]
        choice = routing.request_trial(store)
        enforce(choice["trial_task_id"] == task["id"], "没有复现旧版的跨平台关联")
        data = dict(target=target, original=task["reason"], revision=choice["revision"])
    elif operation in ("inspect", "withdraw"):
        choice = routing.find(store, "test")
        enforce(choice["trial_state"] == "assigned" and choice["trial_mismatch"]
                and choice["revision"] == data["revision"], "旧版分配未提示或被自动改动")
        if operation == "withdraw":
            routing.change(store, choice, "cancel_trial")
            task, = routing.board(store)["tasks"]
            enforce(task["reason"] == data["original"], "撤回后未恢复原任务")
    elif operation == "route":
        routing.request_trial(store, "new")
        routing.schedule(store, tuple(data["target"]))
        choice = routing.find(store, "new")
        enforce(not choice["trial_mismatch"] and choice["trial_target"] == "知乎 · 试运营样稿",
                "未找到对应平台的样稿")
        data.update(assigned=choice["trial_task_id"], revision=choice["revision"])
    else:
        routing.schedule(store, tuple(data["target"]))
        choice = routing.find(store, "new")
        enforce(choice["trial_task_id"] == data["assigned"] and choice["revision"] == data["revision"],
                "跨版本重新分配了试验")
        tasks = {row["id"]: row for row in routing.board(store)["tasks"]}
        enforce(len(tasks) == 2 and len(tasks[data["assigned"]]["changes"]) == 1, "重复生成任务或试验")
        enforce(not routing.find(store, "test").get("trial_task_id"), "已撤回的试验重新生效")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "产生外部操作、许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-routing-", BASE, "experiment_assignment", STAGES, stage)

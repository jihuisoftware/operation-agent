"""A lost receipt can only stop the exact successor, including across plugin rollbacks."""
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from package_upgrade import enforce
from search_drift_window_rollback import authorize, inspect
from upgrade_articles import learn
from version_steps import replay

BASE = "e0e44b4dbb305e3e62904d0997627048ac43c577"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active", restart="active")


def stage(store, operation, data):
    from plugins.operations import search_lessons, search_schedule, workspace_broker

    if operation == "original":
        _, _, scope = learn(store, "")
        data["context"] = dict(scope, worker="local-fixture")
    context = data["context"]
    workspace_broker.poll(store.workspace, context["account"], context["worker"], True, read_protocol=2)

    def call(action, **fields):
        return search_lessons.request(store, dict(context, action=action, **fields))

    now = datetime.now(ZoneInfo(store.policy()[1]["timezone"])).replace(hour=8, minute=59, second=0, microsecond=0)
    with patch.object(search_schedule, "now", return_value=now.timestamp()) as clock:
        if operation == "original":
            data["first"] = authorize(call, ["09:00", "09:01", "09:02"], clock)
            return data
        clock.return_value = data["first"]["due"]
        if operation == "upgrade":
            result = call("finish", **data["first"]["ref"], ids=["one"])
            data["next"] = dict(data["first"]["start"], ticket=result["ticket"])
        elif operation == "rollback":
            clock.return_value += 60
            second = call("schedule_next", **data["next"])
            step = dict(revision=second["revision"], attempt=second["attempt"])
            for phase in ("navigate", "ready", "observe"):
                call("gate", **step, phase=phase)
            call("finish", **step, ids=["two"])
        elif operation == "resume":
            clock.return_value += 61
            try:
                call("cancel", **data["first"]["ref"])
            except ValueError as exc:
                enforce("搜索已结束" in str(exc), "迟到清理被拒绝的原因不符")
            else:
                raise AssertionError("旧清理请求错误取消了回退后新建的时段")
            status = call("status")
            item = status["timing"]["booking"]
            enforce(item["state"] == "waiting" and len(item["completed"]) == 2, "回退后记录变化")
            call("schedule_cancel", id=item["id"], revision=status["revision"], session=status["session"])
            later = authorize(call, ["09:03", "09:04"], clock)
            call("finish", **later["ref"], ids=["three"])
            data["lost"] = later["ref"]
        else:
            clock.return_value += 181
            call("cancel", **data["lost"], reason="unknown")
            status = call("status")
            item = status["timing"]["booking"]
            enforce(item["state"] == "cancelled" and item["completed"] == [{"at": "09:03", "count": 1}],
                    "重启清理丢失已完成记录")
        state, lease = inspect(store)
        enforce(not lease and "pending" not in state and "ticket" not in call("status"), "重发预约许可或占用账号")
        if operation == "restart":
            enforce(not {"cleanup", "proof", "remaining", "term"}.intersection(state["booking"]),
                    "已撤销预约保留了后续凭据")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-search-lost-", BASE, "search_lessons", STAGES, stage)

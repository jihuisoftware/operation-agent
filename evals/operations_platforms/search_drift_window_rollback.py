"""Verify that only the authorized scheduled attempt can freeze a custom search."""
from datetime import datetime
import json
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from package_upgrade import enforce
from upgrade_articles import learn
from version_steps import replay

BASE = "e3a87f1aa062adb2ddee0709f3c66a5281b344e4"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active")
TERM = "茶园访问演练"


def authorize(call, times, clock):
    status = call("status")
    request = dict(session=status["session"], revision=status["revision"])
    approval = call("schedule_series", **request, review=status["timing"]["review"], keyword=TERM, times=times)
    clock.return_value = approval["timing"]["booking"]["due"]
    start = dict(**request, mode="search", ticket=approval["ticket"], keyword=TERM, guard_version=1)
    attempt = call("schedule_next", **start)["attempt"]
    ref = dict(attempt=attempt, revision=request["revision"])
    for phase in ("navigate", "ready", "observe"):
        call("gate", **ref, phase=phase)
    return dict(start=start, ref=ref, due=clock.return_value)


def reject(call, action, fields):
    try:
        call(action, **fields)
    except ValueError as exc:
        enforce("预约" in str(exc), "旧任务被拒绝的原因不符")
    else:
        raise AssertionError("旧任务仍能冻结规则或占用新时段")


def inspect(store):
    with store.connection() as db:
        raw = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        lease = db.execute("SELECT expires FROM directory.account_leases").fetchone()
        enforce(TERM not in raw, "规则中留下了演练搜索词")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "搜索教学产生了外部动作或扣额")
    return json.loads(raw), lease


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
            data["first"] = authorize(call, ["09:00", "09:01"], clock)
        elif operation == "rollback":
            clock.return_value = data["first"]["due"] + 65
            reject(call, "schedule_next", data["first"]["start"])
            enforce(call("status")["passes"] == 2, "旧版丢失搜索验证")
            data["second"] = authorize(call, ["09:03", "09:04"], clock)
        else:
            expired = operation == "upgrade"
            step = data["first" if expired else "second"]
            _, lease = inspect(store)
            enforce(lease and lease[0] > time.time(), "实际租约先于模拟预约到期，无法核验边界")
            clock.return_value = step["due"] + (31 if expired else 2)
            report = dict(step["ref"], reason="layout")
            if expired:
                reject(call, "drift", report)
                call("cancel", **step["ref"])
                status = call("status")
                enforce(status["revision"] == step["ref"]["revision"] and status["article"]["passes"] == 2,
                        "迟到结果破坏原搜索或正文规则")
            else:
                frozen = call("drift", **report)
                enforce(frozen.get("blocked") == "layout", "有效改版结果未冻结")
    state, lease = inspect(store)
    if operation in ("upgrade", "resume"):
        enforce(not lease and "pending" not in state, "仍占用账号")
        enforce("remaining" not in state["booking"] and "proof" not in state["booking"], "后续预约仍可执行")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-search-drift-", BASE, "search_lessons", STAGES, stage)

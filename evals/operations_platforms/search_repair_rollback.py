"""Read the same frozen search lesson before and after a repair, with no remote traffic."""
from package_upgrade import enforce
from version_steps import replay

BASE = "a42abc8c7afbb0b57d8d9a0746f93994307d38e0"
STEPS = dict(original="legacy", explore="active", frozen="legacy", confirm="active",
             unverified="legacy", verify="active")
OLD = dict(path="/search", parameter="q", layout="article")
ENTRY = dict(path="/find", parameter="keyword")
NEW = dict(**ENTRY, layout="list")


def client(store, site):
    from plugins.operations import search_lessons, workspace_broker

    scope = store.scope
    ctx = dict(account=scope["account"], epoch=scope["run_epoch"], worker="local-fixture", site=site)
    workspace_broker.poll(store.workspace, ctx["account"], ctx["worker"], True, read_protocol=2)
    current = search_lessons.request(store, dict(ctx, action="status"))

    def call(action, **fields):
        if action in ("save", "replace", "probe", "begin"):
            fields.update(session=current["session"])
        if action not in ("history", "status"):
            fields.update(revision=current["revision"])
        result = search_lessons.request(store, dict(ctx, action=action, **fields))
        current.update(result)
        return result

    return call


def confirm_trials(call):
    for word, item in (("花茶", "tea"), ("手冲", "coffee")):
        attempt = call("begin", mode="trial", keyword=word, guard_version=1)["attempt"]
        for phase in ("navigate", "observe"):
            call("gate", attempt=attempt, phase=phase)
        call("finish", attempt=attempt, ids=[item])
    enforce(call("status")["passes"] == 2, "两次独立试跑没有生效")


def reject_search(call):
    try:
        call("begin", mode="search", keyword="试用", guard_version=1)
    except ValueError as exc:
        enforce("请先确认示范" in str(exc), "未能核对暂停或验证状态")
        return
    raise AssertionError("未验证的步骤获得搜索权限")


def original(call):
    call("save", rule=OLD)
    confirm_trials(call)
    attempt = call("begin", mode="search", keyword="试用", guard_version=1)["attempt"]
    call("drift", attempt=attempt, reason="layout")


def explore(call):
    attempt = call("probe", repair_version=1, entry=ENTRY, keyword="示范", guard_version=1)["attempt"]
    for phase in ("navigate", "ready", "observe"):
        call("gate", attempt=attempt, phase=phase)
    offered = call("suggest", attempt=attempt, rule=NEW, count=1)
    enforce(offered["suggestion"]["rule"] == NEW, "修复候选不匹配")
    reject_search(call)


def frozen(call):
    status = call("status")
    enforce(status["blocked"] == "layout" and status["rule"] == OLD, "旧版读取到了未确认的候选")
    reject_search(call)


def confirm(call):
    call("replace", rule=NEW)


def unverified(call):
    status = call("status")
    enforce(status["rule"] == NEW and status["passes"] == 0, "回退继承了旧的试跑次数")
    reject_search(call)


def verify(call):
    confirm_trials(call)
    prior, = call("history")["history"]
    enforce(prior["blocked"] == "layout" and prior["quality"]["search"]["started"] == 1,
            "修复探索改变了原版统计")


HANDLERS = {"original": original,
            "explore": explore,
            "frozen": frozen,
            "confirm": confirm,
            "unverified": unverified,
            "verify": verify}


def stage(store, operation, data):
    from plugins.operations import manual_platforms

    if operation == "original":
        scope = store.scope
        page, = manual_platforms.change(store.workspace, dict(
            action="add_platform", business_id=scope["business_id"], account_id=scope["account"],
            name="公开演练", url="https://library.example/"))["manual_platforms"]
        data["site"] = page["id"]
    call = client(store, data["site"])
    HANDLERS[operation](call)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.account_leases").fetchone(), "账号未释放")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "教学产生了外部动作")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-search-repair-", BASE, "search_lessons", STEPS, stage)

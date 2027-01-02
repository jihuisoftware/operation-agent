"""A stale or downgraded article candidate cannot overwrite a verified layout."""
import time

from package_upgrade import enforce
from upgrade_articles import PATH, TITLE, TEXT, learn
from version_steps import replay

BASE = "2e4f7f4cb201ef0497d9055a64744076052937cf"
STAGES = dict(original="legacy", propose="active", stale="legacy", observe="active",
              rollback="legacy", confirm="active", downgrade="legacy", resume="active")


def inspect(call, request, **options):
    ready = call(request, path=PATH, **options)
    call("article_observe", path=PATH, attempt=ready["attempt"])
    return ready


def finish(call, permit, layout="main"):
    return call("article_finish", attempt=permit["attempt"], layout=layout, digest="")


def reject(call, action, **fields):
    try:
        call(action, **fields)
    except ValueError as exc:
        enforce("变化" in str(exc), "拒绝原因与许可失效不符")
    else:
        raise AssertionError("旧版接受了新版专用凭据")


def stage(store, operation, data):
    from plugins.operations import search_lessons, workspace_broker

    if operation == "original":
        api, search, scope = learn(store, "")
        status = api("status")
        data["context"] = dict(scope, search=search, worker="local-fixture", session=status["session"],
                               revision=status["revision"])
    ctx = data["context"]
    workspace_broker.poll(store.workspace, ctx["account"], ctx["worker"], True, read_protocol=2)

    def call(action, **fields):
        return search_lessons.request(store, dict(ctx, action=action, **fields))

    def propose():
        result = finish(call, inspect(call, "article_propose"))
        data["candidate"] = result["candidate"]

    def stale():
        reject(call, "article_adopt", path=PATH, layout="main", candidate=data["candidate"])

    def observe():
        changed = inspect(call, "article_recheck", layout="main", candidate=data["candidate"])
        enforce(finish(call, changed, "article").get("layout_changed"), "同址改版未停止")
        propose()
        ready = inspect(call, "article_recheck", layout="main", candidate=data["candidate"])
        data.update(attempt=ready["attempt"], expires=ready["expires"])

    def rollback():
        enforce(time.time() < data["expires"], "演练进程未在许可期限内就绪")
        reject(call, "article_finish", attempt=data["attempt"], layout="main", digest="")

    def confirm():
        checked = finish(call, data)
        enforce(checked["candidate"] != data["candidate"], "复核没有换发凭据")
        data["candidate"] = checked["candidate"]

    def downgrade():
        enforce(time.time() < data["expires"], "演练进程未在确认期限内就绪")
        stale()

    def resume():
        adopted = call("article_adopt", path=PATH, layout="main", candidate=data["candidate"])
        enforce(adopted["article"]["passes"] == 0 and adopted["article"]["version"] == 2, "继承了原版验证次数")
        ctx["revision"] = adopted["revision"]
        for path in ("/post/middle", "/post/last"):
            step = call("article_begin", mode="trial", path=path, guard_version=1)
            call("article_observe", path=path, attempt=step["attempt"])
            ctx["revision"] = finish(call, step)["revision"]

    if operation != "original":
        handlers = dict(propose=propose, stale=stale, observe=observe, rollback=rollback,
                        confirm=confirm, downgrade=downgrade, resume=resume)
        handlers[operation]()
    state = search_lessons.request(store, {k: ctx[k] for k in ("site", "worker", "account", "epoch")} | {"action": "status"})
    expected = "main" if operation == "resume" else "article"
    enforce(state["article"]["rule"]["layout"] == expected and state["article"]["passes"] == 2,
            "原规则被提前替换或新版验证不完整")
    with store.connection() as db:
        raw = db.execute("SELECT data FROM directory.search_lessons").fetchone()[0]
        private = [PATH, TITLE, TEXT, ctx["search"]]
        if "candidate" in data:
            private.append(data["candidate"])
        enforce(all(value not in raw for value in private), "保存了原始材料或候选凭据")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "学习产生了外部动作")
        enforce(not db.execute("SELECT 1 FROM directory.charges UNION ALL SELECT 1 FROM objects WHERE kind='source'").fetchone(),
                "学习自动入库或扣额")
        if operation == "resume":
            previous, = db.execute("SELECT layout,passes FROM directory.article_lesson_versions").fetchall()
            enforce(tuple(previous) == ("article", 2), "原版历史不完整")
            enforce(not db.execute("SELECT 1 FROM directory.account_leases").fetchone(), "账户仍被占用")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-layout-review-", BASE, "article_lessons", STAGES, stage)

"""Keep an operator-reported attempt fenced while running an older plugin."""

from package_upgrade import enforce
from site_reply_rollback import receive, request, EDITED
from version_steps import replay

BASE = "088263a38c41360448e5dda732703569d94dda67"


def setup(store, data):
    from plugins.operations.dashboard import message_api as api

    receive(store, data)
    ident = data["id"]
    api.update(ident, request(api.detail(ident), "site_author", text=EDITED, confirmed=True))
    data["previous"] = request(api.detail(ident), "site_copy")


def hold(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["id"]
    api.update(ident, request(api.detail(ident), "site_attempt", confirmed=True))
    data["revision"] = api.detail(ident)["revision"]


def denied(api, ident, body):
    from fastapi import HTTPException

    try:
        api.update(ident, body)
    except HTTPException as exc:
        enforce(exc.status_code in (400, 409), "旧操作返回意外错误")
    else:
        raise RuntimeError("已登记的回复再次取得办理或复制权限")


def rollback(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["id"]
    row = api.detail(ident)
    enforce(row["state"] == "site_checking" and not row.get("site_reply"), "回退恢复了旧草稿")
    denied(api, ident, data["previous"])
    for operation in ("take", "handle", "generate", "execute"):
        denied(api, ident, dict(operation=operation, revision=row["revision"]))


def resolve(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["id"]
    row = api.detail(ident)
    enforce(row["revision"] == data["revision"] and row["site_reply"]["text"] == EDITED, "核对依据丢失")
    api.update(
        ident, request(row, "site_conclude", confirmed=True, result="not_sent", note="现场明确核实没有发出")
    )
    enforce(api.detail(ident)["site_reply"]["state"] == "suggested", "未发出结论直接批准了原稿")


def reopen(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["id"]
    denied(api, ident, data["previous"])
    row = api.detail(ident)
    denied(api, ident, request(row, "site_copy"))
    api.update(ident, request(row, "site_review", text="检查后修改的答复"))


def audit(store, data):
    from plugins.operations.dashboard import message_api as api

    hold(store, data)
    ident = data["id"]
    row = api.detail(ident)
    api.update(ident, request(row, "site_conclude", confirmed=True, result="stop", note="无法判断，停止跟进"))
    closed = api.detail(ident)
    enforce(
        closed["state"] == "handled" and not closed.get("site_reply") and not closed["reply"],
        "错误记为已送达",
    )
    enforce([r["result"] for r in closed["site_results"]] == ["stop", "not_sent"], "历史人工结论不符")
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM commands"
            ).fetchone(),
            "出现网站动作",
        )
        enforce(
            not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone(),
            "额外模型调用",
        )


STEPS = {step.__name__: step for step in (setup, hold, rollback, resolve, reopen, audit)}


def stage(store, op, data):
    STEPS[op](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-reply-checks-",
        BASE,
        "messages",
        dict(
            setup="legacy",
            hold="active",
            rollback="legacy",
            resolve="active",
            reopen="legacy",
            audit="active",
        ),
        stage,
    )

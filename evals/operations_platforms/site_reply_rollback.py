"""Preserve manual handling across versions without turning private advice into an action."""

import json

from notification_rollback import ARTICLE, ROWS, client, seed, teach
from package_upgrade import enforce
from version_steps import replay

BEFORE = "546bb2c9f1e1e4e2ebf2745858dfb13a95f99085"
SUGGESTED = "谢谢分享，期待你的下条评论。"
EDITED = "谢谢分享，欢迎一起交流。"


def request(row, operation, **values):
    return {
        "operation": operation,
        "revision": row["revision"],
        "review": row["site_reply"]["review"],
        **values,
    }


def receive(store, data):
    from plugins.operations import messages

    call = client(store, seed(store))
    permit = teach(call, ARTICLE)
    result = call("receive", ARTICLE, prior=permit, rows=ROWS)
    enforce(result["added"] == 1, "旧版没有收到演练评论")
    (row,) = messages.listing(store, account_view=True)["items"]
    data["id"] = row["id"]


def propose(store, data):
    from pytest import MonkeyPatch
    from tests.plugins.operations_support import record_agent_requests
    from plugins.operations.dashboard import message_api as api

    ident = data["id"]
    row = api.detail(ident)
    with MonkeyPatch.context() as patch:
        turns = record_agent_requests(patch, lambda _: {"reply": SUGGESTED})
        api.update(ident, request(row, "site_suggest", confirmed=True, fact=""))
        enforce(
            len(turns) == 1 and json.loads(turns[0][-1]["content"]) == {"comment": ROWS[0][1], "fact": ""},
            "拟稿输入或消耗次数不符",
        )
    row = api.detail(ident)
    enforce(row["site_reply"]["text"] == SUGGESTED, "未保存新版本草稿")
    api.update(ident, request(row, "site_review", text=EDITED))
    data["copy"] = request(api.detail(ident), "site_copy")


def denied(data):
    from fastapi import HTTPException
    from plugins.operations.dashboard import message_api as api

    try:
        api.update(data["id"], data["copy"])
    except HTTPException as error:
        enforce(error.status_code in (400, 409), "过期草稿返回了意外错误")
        return
    raise RuntimeError("旧确认被复用")


def take(store, data):
    from plugins.operations.dashboard import message_api as api

    record = api.detail(data["id"])
    enforce(
        "site_reply" not in record and EDITED not in str(record) and not record["reply"], "旧客户端看到新草稿"
    )
    denied(data)
    api.update(data["id"], dict(operation="take", revision=record["revision"]))


def reopen(store, data):
    from plugins.operations.dashboard import message_api as api

    denied(data)
    record = api.detail(data["id"])
    enforce(
        record["state"] == "working" and record["site_reply"]["state"] == "reviewed", "原办理由新版本接管"
    )
    data["copy"] = request(record, "site_copy")
    enforce(api.update(data["id"], data["copy"]) == {"text": EDITED}, "复核改文丢失")


def close(store, data):
    from plugins.operations.dashboard import message_api as api

    record = api.detail(data["id"])
    api.update(data["id"], dict(operation="handle", revision=record["revision"]))


def audit(store, data):
    from plugins.operations.dashboard import message_api as api

    denied(data)
    record = api.detail(data["id"])
    enforce(
        record["state"] == "handled" and not record["reply"] and not record.get("site_reply"),
        "办结后仍可操作",
    )
    with store.connection() as db:
        enforce(
            db.execute("SELECT count(*) FROM events WHERE kind='model_call'").fetchone()[0] == 1,
            "版本切换后出现重复模型调用",
        )
        enforce(
            not db.execute(
                "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "本地草稿产生了平台动作",
        )


def stage(store, operation, data):
    STEPS[operation](store, data)
    return data


STEPS = {step.__name__: step for step in (receive, propose, take, reopen, close, audit)}

if __name__ == "__main__":
    replay(
        __file__,
        "operations-site-advice-",
        BEFORE,
        "messages",
        dict(
            receive="legacy", propose="active", take="legacy", reopen="active", close="legacy", audit="active"
        ),
        stage,
    )

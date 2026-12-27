"""Read-only website evidence must still prevent reopening after a plugin downgrade."""

from datetime import UTC, datetime

from notification_origin_rollback import compact, receive
from notification_rollback import ARTICLE, ROWS, client
from package_upgrade import enforce
from site_reply_checks_rollback import denied
from site_reply_rollback import request
from version_steps import replay

BASE = "c11a05f12e52d89904b7b7c5c380fe88b4009afb"
REPLY = "收到，感谢建议。"


def seed(store, data):
    from plugins.operations.dashboard import message_api as api

    receive(store, data)
    ident = data["original"]
    api.update(ident, request(api.detail(ident), "site_author", text=REPLY, confirmed=True))
    api.update(ident, request(api.detail(ident), "site_attempt", confirmed=True))
    data["stale"] = request(
        api.detail(ident), "site_conclude", confirmed=True, result="not_sent", note="原窗口的过时核对"
    )


def observe(store, data):
    from plugins.operations.dashboard import message_api as api

    call = client(store, data["site"])
    ident = data["original"]
    ref = api.detail(ident)["site_reply"]["origin"]
    args = dict(
        rule=ARTICLE, prior=call("inspect", ARTICLE), message=ident, match=ref["match"], purpose="check_reply"
    )
    first = call("comment_begin", **args)
    native, comment = ROWS[0]
    key = compact(native)
    enforce(first["selector"] == compact([first["challenge"], key]), "原评论编号不符")
    proof = compact([first["challenge"], key, comment])
    second = call("comment_finish", **args, ticket=first["ticket"], proof=proof)
    posted = datetime.now(UTC).isoformat()
    nonce = second["challenge"]
    identity = compact([key, "receipt-one"])
    evidence = dict(
        identity=identity,
        author=compact([nonce, "author", compact("local-person")]),
        posted=posted,
        words=compact([nonce, "reply", key, identity, posted, REPLY]),
    )
    data["check"] = call("reply_finish", **args, proof=proof, ticket=second["ticket"], evidence=evidence)
    enforce(data["check"]["state"] == "matched", "未比对到本人的回复")


def rollback(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["original"]
    row = api.detail(ident)
    enforce(row["state"] == "site_checking" and REPLY not in str(row), "旧版暴露已观察的草稿")
    denied(api, ident, data["stale"])
    for operation in ("take", "handle", "execute"):
        denied(api, ident, dict(operation=operation, revision=row["revision"]))


def resolve(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["original"]
    row = api.detail(ident)
    enforce(row["site_reply"]["observation"] == data["check"], "重启后网页观察丢失")
    denied(
        api, ident, request(row, "site_conclude", confirmed=True, result="not_sent", note="不能按未发出办理")
    )
    api.update(
        ident, request(row, "site_conclude", confirmed=True, result="replied", note="已核对本人回复和日期")
    )


def audit(store, data):
    from plugins.operations.dashboard import message_api as api

    row = api.detail(data["original"])
    enforce(
        row["state"] == "handled" and not row["reply"] and not row.get("site_reply"), "把人工结论当作自动发送"
    )
    (record,) = row["site_results"]
    enforce(record["observation"] == data["check"] and record["result"] == "replied", "人工结论缺少网页依据")
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "出现写许可或外发动作",
        )
        enforce(
            not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone(),
            "出现模型请求",
        )


STEPS = {fn.__name__: fn for fn in (seed, observe, rollback, resolve, audit)}


def stage(store, step, data):
    STEPS[step](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-self-reply-",
        BASE,
        "site_reply",
        dict(seed="legacy", observe="active", rollback="legacy", resolve="active", audit="active"),
        stage,
    )

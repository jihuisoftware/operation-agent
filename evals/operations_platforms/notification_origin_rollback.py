"""Alternate releases during a manual, read-only check of one previously received comment."""

import hashlib
import json

from notification_rollback import ARTICLE, ROWS, client, seed, teach
from package_upgrade import enforce
from site_reply_rollback import request
from version_steps import replay

BEFORE = "12ee023c27c80ac3354c82cd9d463bdcd9e34875"
TEXT = ROWS[0][1]
NATIVE = "newer-22"
REPLY = "谢谢反馈。"


def compact(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def receive(store, data):
    from plugins.operations.dashboard import message_api as api

    data["site"] = seed(store)
    call = client(store, data["site"])
    permit = teach(call, ARTICLE)
    enforce(call("receive", ARTICLE, prior=permit, rows=ROWS)["added"] == 1, "旧库收件不完整")
    data["original"] = api.listing(platform=data["site"], source="reply")["items"][0]["id"]


def selection(row):
    origin = row["site_reply"]["origin"]
    return dict(message=row["id"], match=origin["match"], purpose="copy")


def upgrade(store, data):
    from plugins.operations.dashboard import message_api as api

    call = client(store, data["site"])
    rows = [*ROWS, [NATIVE, TEXT]]
    prepare = call("prepare", ARTICLE, prior=call("inspect", ARTICLE))
    permit = call("seal", ARTICLE, prior=prepare, fingerprint=compact(rows))
    result = call("receive", ARTICLE, prior=permit, rows=rows)
    enforce(result == dict(added=1, skipped=1), "重复收件")
    enforce("origin" not in api.detail(data["original"])["site_reply"], "给旧评论推断了新身份")
    items = api.listing(platform=data["site"], source="reply")["items"]
    (ident,) = [item["id"] for item in items if item["id"] != data["original"]]
    api.update(ident, request(api.detail(ident), "site_author", text=REPLY, confirmed=True))
    data["selected"] = selection(api.detail(ident))


def reject(store, data):
    call = client(store, data["site"])
    try:
        call("comment_begin", ARTICLE, prior=call("inspect", ARTICLE), **data["selected"])
    except ValueError:
        return
    raise RuntimeError("旧版或已变化的原评论引用仍可定位")


def rollback(store, data):
    from plugins.operations.dashboard import message_api as api

    reject(store, data)
    ident = data["selected"]["message"]
    row = api.detail(ident)
    enforce("origin" not in row["site_reply"], "旧版意外启用单条核对")
    enforce(api.update(ident, request(row, "site_copy")) == {"text": REPLY}, "回退后无法本地读取原草稿")
    api.update(ident, dict(operation="take", revision=row["revision"]))


def recheck(store, data):
    from plugins.operations.dashboard import message_api as api

    reject(store, data)
    data["selected"] = selection(api.detail(data["selected"]["message"]))
    call = client(store, data["site"])
    prior = call("inspect", ARTICLE)
    args = dict(rule=ARTICLE, prior=prior, **data["selected"])
    grant = call("comment_begin", **args)
    challenge = grant["challenge"]
    enforce(grant["selector"] == compact([challenge, compact(NATIVE)]), "同文评论定位错误")
    proof = compact([challenge, compact(NATIVE), TEXT])
    result = call("comment_finish", ticket=grant["ticket"], proof=proof, **args)
    enforce(result == dict(matched=True, text=REPLY), "未能核对原稿")


def close(store, data):
    from plugins.operations.dashboard import message_api as api

    ident = data["selected"]["message"]
    api.update(ident, dict(operation="handle", revision=api.detail(ident)["revision"]))


def audit(store, data):
    from plugins.operations.dashboard import message_api as api

    reject(store, data)
    row = api.detail(data["selected"]["message"])
    enforce(row["state"] == "handled" and not row["reply"] and not row.get("site_reply"), "办结后仍可操作")
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "生成了外发动作",
        )
        enforce(
            not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone(),
            "触发模型请求",
        )


STEPS = {step.__name__: step for step in (receive, upgrade, rollback, recheck, close, audit)}


def stage(store, operation, data):
    STEPS[operation](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-comment-origin-",
        BEFORE,
        "web_notification_lessons",
        {
            "receive": "legacy",
            "upgrade": "active",
            "rollback": "legacy",
            "recheck": "active",
            "close": "legacy",
            "audit": "active",
        },
        stage,
    )

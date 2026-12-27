"""Verify one-off drafts, answer versions and site removal across a real plugin downgrade."""

from package_upgrade import enforce
from site_answers_pair import BASE, audit, propose, remember, reuse, seed
from site_reply_rollback import request
from version_steps import replay


def receive(store, data):
    from pytest import MonkeyPatch
    from plugins.operations.dashboard import message_api as api
    from tests.plugins.operations_support import record_agent_requests

    data.update(seed(store))
    with MonkeyPatch.context() as patch:
        wire = record_agent_requests(patch, lambda values: {"reply": values["fact"]})
        propose(api, api.detail(data["ids"][0]))
        enforce(len(wire) == 1, "单条拟稿重复调用模型")


def adopt(store, data):
    from plugins.operations.dashboard import message_api as api

    first, _, other, *_ = data["ids"]
    api.update(first, remember(api.detail(first)))
    data["intent"] = reuse(api.detail(other))


def old_close(store, data):
    from fastapi import HTTPException
    from plugins.operations.dashboard import message_api as api

    first, _, other, *_ = data["ids"]
    enforce("answer" not in api.detail(other)["site_reply"], "旧版误读了本站答复")
    try:
        api.update(other, data["intent"])
    except HTTPException as exc:
        enforce(exc.status_code == 400, "回退版本拒绝请求的原因不明")
    else:
        raise RuntimeError("旧版错误消费了答复")
    api.update(first, dict(operation="handle", revision=api.detail(first)["revision"]))


def recover(store, data):
    from plugins.operations.dashboard import message_api as api

    _, _, other, near, *_ = data["ids"]
    enforce("text" not in api.detail(near)["site_reply"]["answer"], "模糊匹配了另一条评论")
    api.update(other, reuse(api.detail(other)))
    (entry,) = api.answer_book(data["site"])["items"]
    enforce(entry["uses"] == 1 and entry["question"], "原评论办结后丢失复用依据")
    approved = api.update(other, request(api.detail(other), "site_copy"))
    enforce(approved["text"] == entry["text"], "已复核草稿与原答复不符")
    audit(store, 1)


def remove(store, data):
    from plugins.operations import manual_platforms

    manual_platforms.change(
        store.workspace,
        dict(
            action="remove_platform",
            id=data["site"],
            business_id=store.scope["business_id"],
            account_id=store.scope["account"],
        ),
    )


def final(store, data):
    from plugins.operations.dashboard import message_api as api

    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM directory.site_answers UNION ALL SELECT 1 FROM directory.site_answer_uses"
            ).fetchone(),
            "旧版移除平台后仍残留本站答复或复用记录",
        )
    enforce(api.detail(data["ids"][2])["site_reply"]["state"] == "unavailable", "网站移除后仍可操作")
    audit(store, 1)


STEPS = {step.__name__: step for step in (receive, adopt, old_close, recover, remove, final)}


def stage(store, operation, data):
    STEPS[operation](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-site-answers-rollback-",
        BASE,
        "messages",
        dict(
            receive="legacy",
            adopt="active",
            old_close="legacy",
            recover="active",
            remove="legacy",
            final="active",
        ),
        stage,
    )

"""Read old and new phone routes and preserve a shared web comment across an offline rollback."""
import json
from pathlib import Path
from uuid import uuid4


def old_routes(store, enforce):
    from fastapi import Depends, FastAPI
    from starlette.testclient import TestClient
    from plugins.operations.dashboard import message_api, workspace_api

    app = FastAPI()
    for router in (workspace_api.router, message_api.router):
        app.include_router(router, dependencies=[Depends(workspace_api.scope_dependency)])
    scope = store.scope
    params = {"business_id": scope["business_id"], "topic_id": scope["id"]}
    with TestClient(app) as client:
        for path in ("/messages/phone-observations", "/workspaces/phone-metrics", "/workspaces/phone-articles"):
            for action in ("prepare", "receipt"):
                body = {"action": action, "account": scope["account"], "epoch": scope["run_epoch"]}
                response = client.post(path, params=params, json=body)
                enforce(response.status_code in (404, 405), "旧版意外接受手机请求")


def register(store, enforce):
    from plugins.operations import login_status, messages, shared_inbox
    from plugins.operations.notification_intake import _normalize
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(topic="评论回执", goal="核对手机线索", enabled=True, account_id="fixture")
    policy["modules"]["dm"] = True
    policy["receive"] = {"reply": True, "dm": False, "follow": False}
    version = store.configure(policy, version)
    store.claim("web", busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", worker="web", account_id="fixture"))
    event = dict(account=store.scope["account"], epoch=store.scope["run_epoch"], version=version,
                 device="c" * 64, principal="fixture", event=str(uuid4()), post="fixturepost", comment="fixturecomment")
    ready = shared_inbox.handle(store, dict(account=event["account"], epoch=event["epoch"], action="prepare"))
    if "review" in ready:
        event["review"] = ready["review"]
    if ready.get("numbered"):
        Path("numbered-comments").touch()
    other = dict(event, event=str(uuid4()), device="d" * 64)
    for share in (event, other):
        enforce(shared_inbox.handle(store, dict(share, action="receipt")) == {"state": "unknown"}, "未登记就返回成功")
        result = shared_inbox.handle(store, dict(share, action="receive"))
        enforce(result["state"] == "waiting", "网页通知未到时自动处理了线索")
        if ready.get("numbered"):
            number = 2 if share is other else 1
            enforce(result["phone"] == result["sequence"] == number, "登记编号不一致")
        if share is other:
            shared_inbox.handle(store, {"action": "withdraw", "id": result["id"]})
    row = dict(id=event["comment"], sender_id="reader", note_id=event["post"], comment_id=event["comment"],
               text="演练问题")
    messages.read_items(store, "reply", "fixture", _normalize("reply", [row]), auto=False, day=local_day(policy))
    Path("phone-comment-fixture.json").write_text(json.dumps([event, other]))


def exercise(stage, workspace, enforce, primary):
    if stage in ("seed", "rollback"):
        old_routes(primary, enforce)
    if stage == "seed":
        return
    store = workspace(Path.cwd() / "phone-inbox").store()
    if stage == "upgrade":
        register(store, enforce)
    if stage != "rollback":
        from plugins.operations import shared_inbox

        events = json.loads(Path("phone-comment-fixture.json").read_text())
        for event, state in zip(events, ("linked", "withdrawn"), strict=True):
            result = shared_inbox.handle(store, dict(event, action="receipt"))
            expected = {"state": state}
            if state == "linked" and Path("numbered-comments").exists():
                expected.update(phone=1, sequence=1)
            enforce(result == expected, "手机评论核对结果变化")
    with store.connection() as db:
        counts = db.execute("""SELECT (SELECT count(*) FROM directory.phone_comment_events),
            (SELECT count(*) FROM directory.phone_comment_refs), (SELECT count(*) FROM directory.inbound_messages),
            (SELECT count(*) FROM actions), (SELECT count(*) FROM commands)""").fetchone()
        enforce(tuple(counts) == (2, 1, 1, 0, 0), "核对或回退生成了额外线索、通知或执行动作")
    if stage == "return":
        print("old phone routes rejected, one web comment retained, one withdrawn, no reply queued")

"""The original scheduler must see a held notification as verification-only after hand-back."""
import json
from pathlib import Path
import uuid


def seed(store, enforce, web):
    from plugins.operations import login_status, messages, message_review, phone_control, workflow
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(enabled=True, paused=False, topic="网页交还" if web else "交还手机", goal="保留人工处理", account_id="fixture")
    policy["modules"]["dm"] = True
    store.configure(policy, version)
    store.claim("web", busy=True)
    login = dict(platform="xiaohongshu", state="logged_in", account_id="fixture", worker="web")
    login_status.observe(store, login)
    workflow.generate = lambda *args, **kwargs: dict(actions=["reply"], reply="离线答复", reason="合成通知")
    for target in ("approved", "retry", "queued"):
        messages.read_items(store, "reply", "fixture", [{"id": target, "text": target}],
                            auto=False, day=local_day(policy))
        item = next(row for row in messages.listing(store)["items"] if row["text"] == target)
        ident = item["id"]
        operations = ["generate", "approve"]
        if target != "approved":
            operations.append("execute")
        if target == "retry":
            operations.append("verify_review")
        for operation in operations:
            revision = messages.detail(store, ident)["revision"]
            message_review.decide(store, ident, {"operation": operation, "revision": revision})
            if target == "retry" and operation in ("execute", "verify_review"):
                command = store.claim("web")
                outcome = ({"state": "unknown"} if operation == "execute"
                           else {"state": "failed", "not_applied": ["reply"]})
                store.acknowledge(command["id"], "web", outcome)
        if target == "retry":
            enforce(messages.detail(store, ident)["can_retry"], "演练未建立接管前的未生效证据")
    scope = store.scope
    if web:
        from plugins.operations import readiness
        peer = store.workspace.create("同账号接管", business=scope["business_id"])
        sibling = store.workspace.store(peer["business_id"], peer["topic_id"])
        idle = readiness.takeover(sibling, "operator", True, only_if_idle=True)
        enforce(idle.get("needs_confirmation"), "未识别同账号的旧队列")
        readiness.takeover(sibling, "operator", True)
        readiness.takeover(sibling, "operator", False)
        return
    token = str(uuid.uuid4())
    pause = dict(action="pause", id=token, business=scope["business_id"], topic=scope["id"],
                 account=scope["account"], epoch=scope["run_epoch"])
    enforce(phone_control.control(store.workspace, pause)["state"] == "held", "手机接管失败")
    release = phone_control.control(store.workspace, dict(action="release", id=token))
    enforce(release["state"] == "released", "手机交还失败")
    login_status.observe(store, login)


def exercise(stage, workspace, enforce, *, web=False):
    from plugins.operations import messages, message_review
    from plugins.operations.policy import local_day

    if stage == "seed":
        return
    directory = workspace(Path.cwd() / ("web-handover" if web else "notification-handover"))
    owner = Path("handover-owner.json")
    if web and stage == "upgrade":
        scope = directory.store().scope
        owner.write_text(json.dumps([scope["business_id"], scope["id"]]))
    store = directory.store(*json.loads(owner.read_text())) if web else directory.store()
    if stage == "upgrade":
        seed(store, enforce, web)
    version, policy = store.policy()
    result = message_review.execute_approved_notifications(store, policy, local_day(policy), version)
    enforce(result == "没有可执行的已通过通知", "旧审批再次入队")
    items = messages.listing(store)["items"]
    enforce(len(items) == 3, "交还后通知丢失")
    for item in items:
        view = messages.detail(store, item["id"])
        enforce(view["flow_state"] == "verify" and not view["can_retry"], "回退重新允许发送或重试")
        enforce(view["proposal"]["reply"] == "离线答复", "原审批内容丢失")
    if stage == "rollback":
        # The old broker can still see the pending command in the topic file.
        # It must fail the approval check before receiving permission to write.
        command = store.claim("web")
        enforce(command and command["kind"] == "message_review", "未覆盖旧版领取路径")
        try:
            message_review.check_execution(store, command["id"], "web", submitting=True)
        except messages.Conflict:
            store.acknowledge(command["id"], "web", {"state": "blocked", "submitted": False})
        else:
            raise RuntimeError("旧版仍能提交接管前已排队的通知")
    if stage != "upgrade":
        enforce(store.claim("web") is None, "交还后新增旧任务")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM commands").fetchone()[0] == 3, "通知重复派发")
        enforce(db.execute("SELECT count(*) FROM directory.charges").fetchone()[0] == 2, "通知重复计费")
        enforce(not db.execute("SELECT 1 FROM operator.submissions").fetchone(), "旧版生成了提交许可")
    if stage == "return":
        print("web" if web else "phone", "handover retained, no scheduled dispatch, stale retry or legacy submit")

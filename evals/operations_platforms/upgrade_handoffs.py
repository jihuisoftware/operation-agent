"""Recover an unresolved pilot after a move. Never issue a second handoff."""
from pathlib import Path
from uuid import uuid4


def exercise(stage, workspace, enforce):
    if stage == "seed":
        return
    root = Path.cwd() / "restored-trial-handoff"
    if stage == "rollback":
        try:
            workspace(root)
        except ValueError as exc:
            enforce("开发数据格式已变化" in str(exc), "旧版遇到非预期错误")
            print("legacy reader refused the restored phone handoff directory")
            return
        raise RuntimeError("旧版打开了需要新版核对的交接记录")

    from package_trial import seed
    from plugins.operations import phone_drafts, portable, portable_effects

    target = workspace(root)
    archive = Path.cwd() / "trial-pending.zip"
    source = workspace(Path.cwd() / "original-trial-handoff").store()
    business, topic = source.scope["business_id"], source.scope["id"]
    if stage == "upgrade":
        seed(source)
        context = dict(epoch=source.scope["run_epoch"], account=source.scope["account"])
        card, = phone_drafts.handle(source, dict(context, action="trial_list"))["items"]
        fields = dict(context, id=card["id"], revision=card["revision"], event=str(uuid4()), device="b" * 64)
        info = phone_drafts.handle(source, dict(fields, action="trial_prepare"))
        phone_drafts.handle(source, dict(fields, action="trial_read", review=info["review"]))
        enforce(portable.export_business(source.workspace, business, archive)["pending"] == 1, "遗漏未决交接")
        enforce(portable.restore(target, archive)["paused"], "恢复后业务没有暂停")

    request = dict(action="list", business=business, epoch=target.catalog()["run_epoch"])
    row, = portable_effects.review(target, request)["items"]
    enforce(row["operation"] == "trial_handoff" and row["state"] == "pending", "未决交接被改变")
    restored = target.store(business, topic)
    enforce(not restored.objects("trial_handoff") and not restored.objects("platform_draft"), "带回了交接凭据或正文")
    if stage == "return":
        decision = dict(request, action="review_trial", id=row["id"], review=row["review"], outcome="applied")
        recorded, = portable_effects.review(target, decision)["items"]
        enforce(recorded["state"] == "applied" and restored.scope["paused"], "核对改变了运行状态")
        target.update_state("businesses", business, "resume")
        restored = target.store(business, topic)
        seed(restored)
        context = dict(epoch=restored.scope["run_epoch"], account=restored.scope["account"])
        card, = phone_drafts.handle(restored, dict(context, action="trial_list"))["items"]
        enforce(card["transfer_block"] == "applied", "重新登记平台后丢失防重限制")
        enforce(not restored.objects("platform_receipt"), "人工核对自动建立了作品回执")
        print("handoff retained across restart, confirmed applied, no replay after new enrollment")
    with restored.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits").fetchone(), "核对产生外发任务")

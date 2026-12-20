"""Offline bridge fixture. Keep a single pending lesson permit across an old-plugin read."""
import json
from pathlib import Path
import uuid

APP = {"package": "org.operations.lessonlab", "version": "2", "installer": "null", "digest": "e" * 64}


def sample(index, phase="sample", nonce=None):
    return dict(phase=phase, nonce=nonce or str(uuid.uuid4()), account="alpha", query=f"q{index}",
                result="none" if phase == "armed" else f"item{index}",
                draft="none" if phase == "armed" else f"title{index}")


def call(store, base, operation, revision=None, data=None):
    from plugins.operations.phone_lessons import handle
    body = {**base, "action": operation}
    if revision is not None:
        status = handle(store, {**base, "action": "status"})
        if "review" in status:
            body["review"] = status["review"]
        body.update(revision=revision, app=APP)
        if data is not None:
            body["sample"] = data
    return handle(store, body)


def teach(store, site, device, enforce):
    base = dict(site=site, device=device, account=store.scope["account"], epoch=store.scope["run_epoch"])
    call(store, base, "bind", 0, sample(0))
    call(store, base, "sample", 1, sample(1))
    trial = sample(2, "armed")
    call(store, base, "begin", 2, trial)
    verified = call(store, base, "finish", 3, sample(2, "receipt", trial["nonce"]))
    enforce(verified["board"]["state"] == "ready" and verified["permission"] == "none", "教学试跑状态异常")
    return base


def practice_site(store):
    from plugins.operations.manual_platforms import change
    page = change(store.workspace, dict(action="add_platform", business_id=store.scope["business_id"],
                  account_id=store.scope["account"], name="本机练习", url="https://practice.example/"))["manual_platforms"][0]
    return page["id"]


def prepare(store, enforce):
    site = practice_site(store)
    owner, peer = (teach(store, site, device * 64, enforce) for device in ("a", "b"))
    ready = sample(2, "ready")
    claimed = call(store, owner, "boardPhone", 4, ready)
    guard = call(store, owner, "boardGuard", 4, {**ready, "claim": claimed["claim"]})
    # This file emulates the original handset's local receipt, not a desktop retry.
    receipt = {**ready, "phase": "saved", "permit": guard["permit"]["id"]}
    Path("offline-receipt.json").write_text(json.dumps([owner, peer, receipt]))


def reconcile(store, enforce):
    owner, peer, receipt = json.loads(Path("offline-receipt.json").read_text())
    for device in (owner, peer):
        status = call(store, device, "status")
        enforce(status["board"]["state"] == "pending" and status["board"]["owner"] == (device == owner),
                "未决练习卡归属已变化")
    for client, operation, data in ((peer, "boardReceipt", receipt), (peer, "boardWeb", sample(2, "ready")),
                                    (owner, "boardPhone", sample(2, "ready"))):
        try:
            call(store, client, operation, 4, data)
        except ValueError:
            continue
        raise RuntimeError("回退后接受了其他手机的回执或重复领取")
    for _ in range(2):
        enforce(call(store, owner, "boardReceipt", 4, dict(receipt))["board"]["state"] == "saved",
                "无法重复核对原设备存卡回执")
    enforce(call(store, peer, "status")["board"]["state"] == "saved", "另一端没有看到保存结果")


def cancellation(stage, workspace, enforce):
    if stage == "seed":
        return
    store = workspace(Path.cwd() / "lesson-reservation").store()
    fixture = Path("cancelled-card.json")
    if stage == "upgrade":
        owner = teach(store, practice_site(store), "a" * 64, enforce)
        old = sample(2, "ready")
        call(store, owner, "boardPhone", 4, old)
        enforce(call(store, owner, "status")["board"]["can_cancel"], "未识别未发许可的领取")
        cancelled = call(store, owner, "boardCancel", 4)
        enforce(cancelled["revision"] == 5 and cancelled["board"]["state"] == "ready", "取消未生效")
        fixture.write_text(json.dumps([owner, old]))
    if stage == "return":
        owner, old = json.loads(fixture.read_text())
        try:
            call(store, owner, "boardWeb", 5, old)
        except ValueError as error:
            enforce("已取消" in str(error), "未核对原领取编号")
        else:
            raise RuntimeError("已取消的领取可重复存卡")
        saved = call(store, owner, "boardWeb", 5, sample(2, "ready"))
        enforce(saved["board"]["state"] == "saved", "用户重新确认后不能存卡")
    with store.connection() as db:
        expected = int(stage == "return")
        counts = db.execute("""SELECT (SELECT count(*) FROM directory.cancelled_lesson_cards),
            (SELECT count(*) FROM directory.lesson_board), (SELECT count(*) FROM write_permits),
            (SELECT count(*) FROM write_receipts), (SELECT count(*) FROM commands),
            (SELECT count(*) FROM actions), (SELECT count(*) FROM directory.principal_leases)""").fetchone()
        enforce(tuple(counts) == (1, expected, expected, expected, 0, 0, 0), "取消记录、许可或回执数量不符")
    if stage == "return":
        print("cancelled reservation held across rollback, new confirmation saved one local card")


def exercise(stage, workspace, enforce):
    if stage == "seed":
        return
    store = workspace(Path.cwd() / "lesson-ownership").store()
    if stage == "upgrade":
        prepare(store, enforce)
    if stage == "return":
        reconcile(store, enforce)
    with store.connection() as db:
        saved = int(stage == "return")
        enforce(tuple(db.execute("SELECT count(*),count(saved) FROM directory.lesson_board").fetchone()) == (1, saved),
                "练习卡数量或状态已变化")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "练习卡写许可不唯一")
        enforce(db.execute("SELECT count(*) FROM write_receipts").fetchone()[0] == saved, "回执重复或丢失")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(),
                "离线练习错误地创建了外部操作")
        if saved:
            enforce(not db.execute("SELECT 1 FROM directory.principal_leases UNION ALL SELECT 1 FROM operator.submissions").fetchone(),
                    "练习卡仍占用账号")
            print("lesson card remained pending across rollback, original phone only, one permit and one receipt")

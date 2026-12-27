"""Run signed public comparisons and independent local reviews on both sides of an upgrade."""
from datetime import UTC, datetime
from pathlib import Path
import time

from draft_fields_rollback import deny
from draft_public_rollback import AUTHOR, PUBLIC, check, client, seed
from package_upgrade import enforce
from upgrade_articles import TEXT, TITLE, digest
from version_steps import replay

BASE = "a18124f48359d1eae071fca9f397c4d99084b27a"
EDIT = "同一地址已经改文，门店周末营业时间发生了变化。请重新核对公开资料的日期。"


def observe(call, text=TEXT, path=PUBLIC["path"]):
    from plugins.operations.article_sources import fingerprint

    page = dict(PUBLIC, path=path)
    proof = call("public_inspect", **page)
    permission = call("public_read", review=proof["review"], **page)
    result = call("public_finish", ticket=permission["ticket"], published=datetime.now(UTC).isoformat(),
                  author=digest(permission["challenge"] + ":" + AUTHOR),
                  words=fingerprint(dict(path="", title=TITLE, text=text)), **page)
    return result["state"]


def read(call):
    return call("discrepancies", issued=int(time.time()), page=1, pending_only=False)


def decision(result, index=0):
    row = result["items"][index]
    return dict(issued=result["issued"], page=result["page"], pending_only=False, position=index,
                choice="reopen" if row["reviewed_at"] else "ack", review=row["review"])


def first(store, data):
    seed(store, data, current=True)
    check(store, data)
    call = client(store, data, current=True)
    deny(call, "discrepancies", None, issued=int(time.time()), page=1, pending_only=False)


def upgrade(store, data):
    call = client(store, data, current=True)
    enforce(read(call)["total"] == 0, "旧版正常读数不应列为差异")
    enforce(observe(call, path="/post/another") == "multiple", "升级时没有继承原网址")
    enforce(observe(call, EDIT) == "changed", "同文第二个地址覆盖了原地址")
    review = decision(read(call))
    current = call("review_discrepancy", **review)
    enforce(current["pending"] == 1 and current["total"] == 2, "未单独核对原页改文")
    data["undo"] = decision(current)
    deny(call, "review_discrepancy", None, **review)


def older(store, data):
    call = client(store, data, current=True)
    deny(call, "review_discrepancy", None, **data["undo"])
    enforce(observe(call) == "matched", "旧插件不能复核原文")
    for _ in range(2):
        enforce(observe(call, EDIT) == "changed", "旧插件不能复核改文")
    row, = call("history", page=1, uncertain_only=True)["items"]
    enforce("review" not in row and row["public_check"]["state"] == "changed", "旧版回执不兼容")


def resume(store, data):
    call = client(store, data, current=True)
    current = read(call)
    entries = [(item["number"], item["state"], bool(item["reviewed_at"])) for item in current["items"]]
    enforce(entries == [(1, "changed", False), (1, "changed", True), (2, "multiple", False)], "回退期间差异丢失或重复")
    deny(call, "review_discrepancy", None, **data["undo"])
    reopened = call("review_discrepancy", **decision(current, 1))
    enforce(reopened["pending"] == 3, "新证据覆盖了已登记的人工结论")
    enforce(observe(call, path="/post/another") == "multiple", "旧版本覆盖了第二个地址")
    enforce(read(call)["total"] == 3, "同一地址的重复比对错误产生差异")


def audit(store, data):
    from plugins.operations import portable, recycle_scopes, workspaces

    call = client(store, data, current=True)
    enforce(read(call)["pending"] == 3, "重启后差异丢失")
    with store.connection() as db:
        enforce(db.execute("SELECT outcome FROM directory.web_draft_transfers").fetchone()[0] == "uncertain",
                "核对改写了填写状态")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 "
                               "FROM write_permits UNION ALL SELECT 1 FROM directory.web_draft_reviews").fetchone(),
                "核对产生了其他结论、许可或动作")
    archive = Path.cwd() / "article-observations.zip"
    portable.export_business(store.workspace, store.scope["business_id"], archive)
    restored = workspaces.Workspaces(Path.cwd() / "moved")
    portable.restore(restored, archive)
    with restored.connection() as db:
        enforce(not db.execute("SELECT 1 FROM web_draft_evidence").fetchone(), "迁移携带了原账号的站内证据")
        enforce(db.execute("SELECT count(*) FROM transfer_effects WHERE operation='draft_fill' AND state='held'").fetchone()[0] == 1,
                "迁移没有保持同文防重")
    # Only the disposable, profile-isolated ledger built by this replay is cleared.
    enforce(store.workspace.root.is_relative_to(Path.cwd() / "home"), "仅允许清理临时演练主题")
    with store.workspace.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        topic = db.execute("SELECT * FROM topics WHERE id=?", (store.scope["id"],)).fetchone()
        recycle_scopes.purge_topic(store.workspace, db, topic)
        enforce(not db.execute("SELECT 1 FROM web_draft_evidence UNION ALL SELECT 1 FROM web_draft_checks "
                               "UNION ALL SELECT 1 FROM web_draft_origins").fetchone(), "已清除主题仍保留网页证据")


def step(store, action, data):
    actions = dict(first=first, upgrade=upgrade, older=older, resume=resume, audit=audit)
    actions[action](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-draft-evidence-", BASE, "web_draft_lessons",
           dict(first="legacy", upgrade="active", older="legacy", resume="active", audit="active"), step)

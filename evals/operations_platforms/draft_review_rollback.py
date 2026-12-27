"""Application upgrade, downgrade and a portable move of an unresolved editor handoff."""
from pathlib import Path
import time

from draft_fields_rollback import OLD, WORKER, client, compare, deny, seed
from draft_lookup_rollback import LIMITS, legacy_check, migrate
from package_upgrade import enforce
from version_steps import replay

BASE = "8414c5192b57173b171ffad6752dc0329ab96066"


def listing(store):
    from plugins.operations import attention
    return attention.listing(store, "carryover")


def receipts(call):
    return call("history", None, page=1, pending_only=False, uncertain_only=False, issued=int(time.time()))


def decision(view, choice):
    return dict(issued=view["issued"], page=1, pending_only=False, uncertain_only=False, position=0,
                choice=choice, review=view["items"][0]["choices"][choice])


def previous(store, data):
    data["site"] = seed(store)
    call = client(store, data["site"], True)
    call("adopt", OLD, prior=call("inspect", OLD))
    page = compare(call, OLD, 2)
    choice = dict(option=page["drafts"][0]["option"], limits=LIMITS)
    preview = call("preview", OLD, prior=page, **choice)
    call("fill", OLD, prior=page, ticket=preview["ticket"], accept_autosave=True, **choice)
    # Move only this isolated, unacknowledged test transfer into an earlier operating day.
    with store.connection() as db:
        db.execute("UPDATE directory.web_draft_transfers SET started=started-172800")
    enforce("drafts" not in listing(store), "旧版意外汇总了网页填写")


def review(store, data):
    call = client(store, data["site"], True)
    page = listing(store)
    enforce(not page["total"] and page["drafts"]["total"] == 1, "未发现旧版记录或重复计入发布")
    data["check"] = decision(receipts(call), "public")
    current = call("review_fill", None, **data["check"])
    enforce(not current["pending"] and current["uncertain"] == 1 and "drafts" not in listing(store),
            "人工核对没有独立于原始回执")
    deny(call, "review_fill", None, **data["check"])


def older(store, data):
    legacy_check(store, data)
    call = client(store, data["site"], True)
    deny(call, "review_fill", None, **data["check"])
    view = call("history", None, page=1, uncertain_only=True)
    item, = view["items"]
    enforce(item["transfer"] == "uncertain" and "resolution" not in item, "旧版误读了本地核对")
    enforce("drafts" not in listing(store), "降级仍在提示新提醒")


def restore(store, data):
    from plugins.operations import workspaces

    call = client(store, data["site"], True)
    view = receipts(call)
    enforce(view["items"][0]["resolution"] == "public" and "drafts" not in listing(store), "再次升级丢失核对")
    migrate(store)
    with workspaces.Workspaces(Path.cwd() / "restored").connection() as db:
        enforce(not db.execute("SELECT 1 FROM web_draft_reviews").fetchone(), "迁移带入了原账号的本地结论")
    call("review_fill", None, **decision(view, "reopen"))
    deny(call, "review_fill", None, **data["check"])


def restart(store, data):
    from plugins.operations import login_status

    call = client(store, data["site"], True)
    enforce(listing(store)["drafts"]["total"] == 1 and receipts(call)["pending"] == 1, "撤销后未恢复待核对")
    view = call("compare", OLD, prior=call("inspect", OLD))
    enforce(len(view["drafts"]) == 2 and all(row.get("transfer") == "uncertain" and "option" not in row
            for row in view["drafts"]), "防重丢失")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions "
                               "UNION ALL SELECT 1 FROM write_permits").fetchone(), "核对产生额外动作")
        enforce(db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1, "重复填写")
    business = store.scope["business_id"]
    directory = store.workspace
    other = directory.store(business, directory.create("同站另一主题", business=business)["topic_id"])
    other.claim(WORKER, busy=True)
    enforce(other.scope["account"] == store.scope["account"] and "drafts" not in listing(other),
            "同一账号的其他主题看到了原填写")
    session = dict(worker=WORKER, platform=data["site"], state="logged_in")
    login_status.observe(other, dict(session, account_id="other-person"))
    enforce("drafts" not in listing(store), "其他主题换号后仍显示旧账号的待核对记录")
    login_status.observe(other, dict(session, account_id="local-person"))
    enforce(listing(store)["drafts"]["total"] == 1 and "drafts" not in listing(other), "原账号恢复后主题混用")


def stage(store, operation, data):
    steps = dict(previous=previous, review=review, older=older, restore=restore, restart=restart)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-draft-review-", BASE, "web_draft_lessons",
           dict(previous="legacy", review="active", older="legacy", restore="active", restart="active"), stage)

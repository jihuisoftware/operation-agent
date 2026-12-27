"""Reopen a lesson on both sides of the history protocol; never transfer a manuscript."""

from draft_fields_rollback import OLD, LABELS, client, compare, deny, seed
from package_upgrade import enforce
from version_steps import replay

BASE = "30b0e90e2a27b8b7de66a4300acb031789faca69"
SECOND = dict(OLD, path="/posts/new", order="body-first")


def catalog(call):
    from plugins.operations.web_automation import digest
    return call("library", None, 40, document=digest(41))


def select(call, view, version):
    from plugins.operations.web_automation import digest
    entry, = view["items"]
    saved, = [v for v in entry["versions"] if v["version"] == version]
    body = dict(document=digest(41), issued=view["issued"], channel="draft",
                review=saved["restore"], target_version=version)
    current = call("restore_draft", None, 40, **body)
    row, = current["items"]
    enforce(row["passes"] == 0 and row["version"] == entry["version"] + 1, "回退没有重新开始验证")
    deny(call, "restore_draft", None, sample=40, **body)
    return body


def original(store, data):
    data["site"] = seed(store)
    call = client(store, data["site"], True)
    call("adopt", OLD, prior=call("inspect", OLD))
    compare(call, OLD, 2)
    drift = call("verify", SECOND, 4, call("inspect", SECOND, 4))
    call("adopt", SECOND, 4, drift)
    data["comparison"] = compare(call, SECOND, 5)
    choice = dict(option=data["comparison"]["drafts"][0]["option"], limits={"title": -1, "body": -1})
    ticket = call("preview", SECOND, prior=data["comparison"], **choice)
    data["consent"] = dict(choice, ticket=ticket["ticket"], accept_autosave=True)


def upgrade(store, data):
    call = client(store, data["site"], True)
    entry, = catalog(call)["items"]
    enforce([v["version"] for v in entry["versions"]] == [0], "猜测了旧版未记录的编号")
    drift = call("verify", LABELS, 7, call("inspect", LABELS, 7))
    call("adopt", LABELS, 7, drift)
    compare(call, LABELS, 8)
    view = catalog(call)
    enforce([v["version"] for v in view["items"][0]["versions"]] == [2, 0], "验证过的历史规则缺失")
    data["old"] = select(call, view, 0)


def pending(store, data):
    call = client(store, data["site"], True)
    enforce("versions" not in call("library", None)["items"][0], "旧版看到了未协商的规则历史")
    view = call("inspect", OLD, 12)
    enforce(view["state"]["version"] == 4 and not view["can_compare"], "降级后旧规则自动启用")
    deny(call, "compare", OLD, sample=12, prior=view)
    deny(call, "fill", SECOND, prior=data["comparison"], **data["consent"])


def validate(store, data):
    call = client(store, data["site"], True)
    deny(call, "verify", OLD, sample=41, prior=call("inspect", OLD, 41))
    compare(call, OLD, 42)
    view = catalog(call)
    enforce([v["version"] for v in view["items"][0]["versions"]] == [3, 2], "候选回读丢失历史")
    select(call, view, 2)


def erase(store, data):
    call = client(store, data["site"], True)
    view = call("library", None)
    row, = view["items"]
    enforce(row["passes"] == 0 and row["version"] == 5, "旧版保留了过期授权")
    result = call("erase_draft", None, issued=view["issued"], channel="draft", review=row["erase"])
    enforce(not result["items"], "未删除规则")


def finish(store, data):
    call = client(store, data["site"], True)
    enforce(not catalog(call)["items"], "升级后重新出现已删除历史")
    deny(call, "restore_draft", None, sample=40, **data["old"])
    with store.connection() as db:
        enforce(not db.execute(
            "SELECT 1 FROM directory.web_draft_transfers UNION ALL SELECT 1 FROM commands "
            "UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
        ).fetchone(), "回退产生了额外操作")


def stage(store, operation, data):
    steps = dict(original=original, upgrade=upgrade, pending=pending, validate=validate, erase=erase, finish=finish)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-lesson-versions-", BASE, "web_draft_lessons",
           dict(original="legacy", upgrade="active", pending="legacy", validate="active", erase="legacy", finish="active"),
           stage)

"""Verify older-draft choices and uncertain handoffs across real plugin upgrades."""
from pathlib import Path

from draft_fields_rollback import OLD, WORKER, client, compare, deny, seed
from package_upgrade import enforce
from version_steps import replay

BASE = "c5d1975f608cf9bcb00c86e7c15f83f2adabbb49"
LIMITS = dict(title=-1, body=-1)


def prepare(store, data):
    data["site"] = seed(store)
    call = client(store, data["site"], True)
    call("adopt", OLD, prior=call("inspect", OLD))
    compare(call, OLD, 2)
    for index in range(12):
        store.put("content", dict(title=f"排班表{index}", body="其他稿件"))


def find(call):
    recent = call("compare", OLD, prior=call("inspect", OLD))
    enforce(not any(d["title"] == "营业时间" for d in recent["drafts"]), "选稿未越过原列表范围")
    result = call("lookup", OLD, prior=recent, query="营业", before=0)
    row, = result["drafts"]
    enforce(row["title"] == "营业时间" and result["review"] == recent["review"], "查找改变了原核对范围")
    return result, row


def choose(store, data, *, consume=False):
    call = client(store, data["site"], True)
    page, row = find(call)
    choice = dict(option=row["option"], limits=LIMITS)
    preview = call("preview", OLD, prior=page, **choice)
    data.update(page=page, consent=dict(choice, ticket=preview["ticket"], accept_autosave=True))
    if consume:
        # Stop with the result unknown. No page, account or browser is used.
        call("fill", OLD, prior=page, **data["consent"])


def downgrade(store, data):
    call = client(store, data["site"], True)
    deny(call, "lookup", OLD, prior=call("inspect", OLD), query="营业", before=0)
    deny(call, "fill", OLD, prior=data["page"], **data["consent"])
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.web_draft_transfers").fetchone(), "旧版误用新版选稿")


def interrupted(store, data):
    choose(store, data, consume=True)


def legacy_check(store, data):
    call = client(store, data["site"], True)
    # Restore an identical text to the recent list under a different manuscript ID.
    store.put("content", dict(title="营业时间", body="周六十点开门", source_ids=[],
                              authorship=dict(kind="human_original", declared=True)))
    recent = call("compare", OLD, prior=call("inspect", OLD))
    row = recent["drafts"][0]
    enforce(row.get("transfer") == "uncertain" and "option" not in row, "旧版未拦截同文")


def migrate(store):
    from plugins.operations import portable, web_automation, web_draft_lookup, workspaces

    archive = Path.cwd() / "older-draft.zip"
    business, topic = store.scope["business_id"], store.scope["id"]
    portable.export_business(store.workspace, business, archive)
    restored = workspaces.Workspaces(Path.cwd() / "restored")
    portable.restore(restored, archive)
    with restored.store(business, topic).connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.web_draft_lessons UNION ALL "
                               "SELECT 1 FROM directory.web_draft_previews UNION ALL "
                               "SELECT 1 FROM directory.principal_leases").fetchone(), "迁移带入了教学或许可")
        # Check the read-only projection without creating a login in the new workspace.
        actor = web_automation.digest("local-person")
        request = dict(query="营业", before=0, review="projection-only")
        same = web_draft_lookup.page(db, topic, ("https://editor.invalid", actor), request)["drafts"]
        enforce(len(same) == 2 and all(item.get("transfer") == "uncertain" and "option" not in item for item in same),
                "迁移后原稿或同文副本丢失待核对状态")
        other = web_draft_lookup.page(db, topic, ("https://other.invalid", actor), request)["drafts"]
        enforce(len(other) == 2 and all("transfer" not in item for item in other), "同文状态跨站点混用")


def finish(store, data):
    call = client(store, data["site"], True)
    page = call("lookup", OLD, prior=call("inspect", OLD), query="营业", before=0)
    rows = page["drafts"]
    enforce(len(rows) == 2 and all(row.get("transfer") == "uncertain" and "option" not in row for row in rows),
            "升级后原稿或同文副本可重新填写")
    deny(call, "fill", OLD, prior=data["page"], **data["consent"])
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1, "重复填写")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands "
                               "UNION ALL SELECT 1 FROM write_permits").fetchone(), "查找产生了发布动作")
    migrate(store)


def stage(store, operation, data):
    from plugins.operations import web_automation

    steps = dict(prepare=prepare, choose=choose, downgrade=downgrade,
                 interrupted=interrupted, legacy_check=legacy_check, finish=finish)
    steps[operation](store, data)
    binding = dict(worker=WORKER, site=data["site"], version=store.policy()[0], local=True)
    access = web_automation.manual_context(store, binding, local=True)
    enforce((access.get("draft_lookup") == 1) == (operation in ("choose", "interrupted", "finish")),
            "普通草稿查找能力声明与版本不符")
    return data


if __name__ == "__main__":
    replay(__file__, "operations-draft-lookup-", BASE, "web_draft_lessons",
           dict(prepare="legacy", choose="active", downgrade="legacy", interrupted="active",
                legacy_check="legacy", finish="active"), stage)

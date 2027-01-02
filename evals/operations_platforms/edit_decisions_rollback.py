"""Reverse one local editorial choice after a legacy client saves an unrelated setting."""
from package_upgrade import enforce
from version_steps import replay

BASE = "baf02fd0925be01499562e2b9a5b99b02bfecad0"
STAGES = dict(seed="legacy", decide="active", edit="legacy", undo="active", inspect="legacy", reopen="active")


def stage(store, operation, data):
    from pytest import raises
    from plugins.operations import content_release, writing_preferences as prefs
    from plugins.operations.writing_drafts import DraftConflict
    from tests.plugins.test_operations_edit_decisions import choose, command, save, setup
    from tests.plugins.test_operations_edit_focus import ideas
    from tests.plugins.test_operations_writing_edits import catalog

    def editions():
        return [content_release.fingerprint(content_release.manuscript(store, key)) for key in data["keys"]]

    page = catalog(store)

    def seed():
        save(store, page, headline="点明主题")
        original, data["keys"] = setup(store)
        enforce(set(ideas(original)) == {"headline", "length"}, "未找到两项独立建议")
        data["editions"] = editions()

    def decide():
        accepted = choose(store, page, "accept")
        hidden = choose(store, accepted, "ignore", "headline")
        data["undo"] = command(hidden, 1)
        enforce(not hidden["suggestions"] and len(hidden["edit_decisions"]) == 2, "决定未保存")

    def edit():
        enforce(page["values"]["length"] == "简短几句" and not page["suggestions"], "旧版丢失采纳或忽略")
        save(store, page, voice="温柔叙述", notes="保留采访对象的说法")

    def undo():
        with raises(DraftConflict):
            prefs.update(store, data["undo"])
        revised = prefs.update(store, command(page, 1))
        enforce(revised["values"] == dict(page["values"], length="灵活"), "撤销覆盖了其他字段")
        enforce(not revised["suggestions"], "撤销后重复建议")
        visible = prefs.update(store, command(revised))
        enforce(list(ideas(visible)) == ["headline"], "没有恢复符合条件的标题建议")
        data["revision"] = visible["revision"]

    def inspect():
        enforce(list(ideas(page)) == ["headline"] and page["values"]["length"] == "灵活", "回退恢复了旧决定")
        enforce(page["values"]["voice"] == "温柔叙述" and page["values"]["notes"] == "保留采访对象的说法",
                "回退丢失旧版手改")

    def reopen():
        inspect()
        enforce(page["revision"] == data["revision"] and len(page["edit_decisions"]) == 2, "产生重复版本或决定")
        enforce(all(r.get("undone") and not r["can_undo"] for r in page["edit_decisions"]), "重复撤销")

    steps = dict(seed=seed, decide=decide, edit=edit, undo=undo, inspect=inspect, reopen=reopen)
    steps[operation]()
    enforce(editions() == data["editions"], "偏好决定更改了原稿")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "产生执行任务、外部操作、授权或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-edit-decisions-", BASE, "writing_preferences", STAGES, stage)

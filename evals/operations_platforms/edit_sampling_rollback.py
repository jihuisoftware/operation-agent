"""An older client may edit one of the copied manuscripts without re-enabling a dismissed suggestion."""
from package_upgrade import enforce
from version_steps import replay

BASE = "5a3b72d52146669ee9fd7a015b29b0b90d168c48"
STAGES = dict(seed="legacy", combine="active", separate="legacy", review="active", restore="legacy", reopen="active")


def stage(store, operation, data):
    from pytest import raises
    from plugins.operations import writing_preferences as prefs
    from plugins.operations.writing_drafts import DraftConflict
    from tests.plugins import test_operations_writing_edits as ordinary
    from tests.plugins.test_operations_edit_decisions import choose, command, save
    from tests.plugins.test_operations_edit_focus import change, ideas, record
    from tests.plugins.test_operations_edit_sampling import inputs

    page = ordinary.catalog(store)

    def seed():
        save(store, page, headline="点明主题")
        for name in ("甲", "乙", "丙", "甲"):
            data["last"] = record(store, name)
        original = ordinary.catalog(store)
        enforce(len(inputs(store)) == 4, "旧版未复现副本重复计票")
        hidden = choose(store, original, "ignore", "headline")
        data["before"] = hidden["outcomes"]["stamp"]

    def combine():
        enforce(len(inputs(store)) == 3 and set(ideas(page)) == {"length"}, "升级后计票重复或恢复了忽略项")
        enforce(len(ideas(page)["length"]["sources"]) == 3, "建议引用了重复样本")
        with raises(DraftConflict):
            prefs.update(store, dict(platform=ordinary.SITE, stamp=page["stamp"], action="accept",
                                     suggestion=ideas(page)["length"]["id"], outcome_stamp=data["before"]))
        data["combined"] = page["outcomes"]["stamp"]

    def separate():
        change(store, data["last"], "甲？", ordinary.ORIGINAL + "再确认一次采访地点。")

    def review():
        enforce(len(inputs(store)) == 4, "旧版改动后的不同成稿未独立纳入")
        enforce("最近 4 篇" in ideas(page)["length"]["evidence"], "未按独立稿件更新分母")
        enforce(page["outcomes"]["stamp"] != data["combined"], "旧版改动未进入复核版本")

    def restore():
        change(store, data["last"], "甲？", ordinary.SHORT)

    def reopen():
        combine()
        restored = prefs.update(store, command(page))
        enforce(set(ideas(restored)) == {"length", "headline"}, "取消忽略未按最新依据重新选择")
        enforce(len(ideas(restored)["headline"]["sources"]) == 3, "取消忽略恢复了重复计票")

    steps = dict(seed=seed, combine=combine, separate=separate, review=review, restore=restore, reopen=reopen)
    steps[operation]()
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "学习产生外部动作、授权或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-edit-sampling-", BASE, "writing_edits", STAGES, stage)

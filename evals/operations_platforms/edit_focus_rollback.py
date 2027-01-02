"""Withheld manuscript changes stay out of recommendations across a plugin rollback."""
from package_upgrade import enforce
from version_steps import replay

BASE = "ad0889575184bb7b3f4741a531f1be0730296497"
STAGES = dict(original="legacy", focus="active", rollback="legacy", resume="active", reopen="legacy")


def stage(store, operation, data):
    from plugins.operations import content_release, writing_preferences as prefs
    from tests.plugins.test_operations_edit_focus import SITE, choose, ideas, record

    page = prefs.catalog(store, SITE)
    if operation == "original":
        prefs.update(store, dict(page, action="save", values={**page["values"], "headline": "点明主题"}))
        data["keys"] = [record(store, name) for name in ("采访甲", "采访乙", "采访丙")]
        page = prefs.catalog(store, SITE)
        data["sample"] = page["outcomes"]["items"][0]["key"]
        data["editions"] = [content_release.fingerprint(content_release.manuscript(store, key)) for key in data["keys"]]
    if operation in ("original", "reopen"):
        enforce(set(ideas(page)) == {"headline", "length"}, "旧版未读到恢复的标题和正文依据")
    elif operation == "focus":
        page = choose(store, page, data["sample"], "title")
        enforce(set(ideas(page)) == {"headline"}, "正文暂停后仍被使用")
        data["headline"] = ideas(page)["headline"]["id"]
    elif operation == "rollback":
        row = next(item for item in page["outcomes"]["items"] if item["key"] == data["sample"])
        enforce(not row["included"] and not page["suggestions"], "旧版意外恢复受限改稿")
        prefs.update(store, dict(page, action="save", values={**page["values"], "voice": "温柔叙述"}))
    else:
        enforce(page["values"]["voice"] == "温柔叙述", "旧版单独保存的口吻丢失")
        enforce(set(ideas(page)) == {"headline"} and ideas(page)["headline"]["id"] == data["headline"],
                "重新升级改变了参考范围或重复学习")
        restored = choose(store, page, data["sample"], "all")
        enforce(set(ideas(restored)) == {"headline", "length"}, "显式恢复后依据缺失")
    enforce(data["editions"] == [content_release.fingerprint(content_release.manuscript(store, key))
                                for key in data["keys"]], "原稿发生变化")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "偏好学习出现执行指令、许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-edit-focus-", BASE, "writing_learning", STAGES, stage)

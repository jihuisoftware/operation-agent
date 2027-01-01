"""Check net edit evidence, withdrawal and explicit adoption in an isolated profile."""
from creative_preview_rollback import original
from package_upgrade import enforce
from version_steps import replay

BASE = "c93d68a658cf34b0a848b025dc8e7a26cd04bdfe"
SITE = "xiaohongshu"


def legacy(store, data):
    from plugins.operations import writing_preferences
    from tests.plugins.test_operations_writing_outcomes import copies, edit

    original(store, data)
    for index, key in enumerate(copies(store, data["before"])):
        edit(store, key, "title", f"这只前爪排第{index + 1}吗？")
    page = writing_preferences.catalog(store, SITE)
    enforce("outcomes" not in page, "旧插件意外提供新版样本")
    data.update(values=page["values"], revision=page["revision"])


def pause(store, data):
    from tests.plugins.test_operations_writing_outcomes import include, page

    current = page(store)
    sample = current["outcomes"]["items"][0]
    enforce(len(current["outcomes"]["items"]) == 3 and len(current["suggestions"]) == 1, "历史改稿未合并")
    disabled = include(store, current, sample, False)
    enforce(not disabled["suggestions"] and disabled["values"] == data["values"], "暂停参考误改偏好")
    data["sample"] = sample["key"]


def previous(store, data):
    from plugins.operations import writing_preferences

    current = writing_preferences.catalog(store, SITE)
    enforce(current["values"] == data["values"], "旧版误改偏好")
    try:
        writing_preferences.update(store, dict(action="outcome", included=True, sample=data["sample"],
                                              platform=SITE, stamp=current["stamp"]))
    except ValueError:
        return
    raise AssertionError("旧版错误接收新版学习操作")


def adopt(store, data):
    from plugins.operations import writing_preferences
    from tests.plugins.test_operations_writing_outcomes import include, page

    current = page(store)
    sample, = [row for row in current["outcomes"]["items"] if not row["included"]]
    enforce(sample["key"] == data["sample"], "回退时丢失暂停状态")
    restored = include(store, current, sample, True)
    suggestion, = restored["suggestions"]
    chosen = writing_preferences.update(store, dict(action="accept", suggestion=suggestion["id"], platform=SITE,
                                        stamp=restored["stamp"], outcome_stamp=restored["outcomes"]["stamp"]))
    enforce(chosen["revision"] == data["revision"] + 1 and chosen["values"]["headline"] == "直接提问",
            "没有按本人确认应用单条偏好")


def restore(store, data):
    from plugins.operations import writing_preferences

    current = writing_preferences.catalog(store, SITE)
    reverted = writing_preferences.update(store, dict(action="restore", platform=SITE, revision=data["revision"],
                                                       stamp=current["stamp"]))
    enforce(reverted["values"] == data["values"], "旧版不能恢复原偏好")


def verify(store, data):
    from tests.plugins.test_operations_writing_outcomes import page

    current = page(store)
    enforce(not current["suggestions"] and current["values"] == data["values"], "同一依据被重复学习")
    enforce(len(store.objects("content")) == 3 and not store.objects("content_release"), "改变了稿件或排期")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "学习操作触发了外部动作")


def stage(store, operation, data):
    operations = dict(legacy=legacy, pause=pause, previous=previous, adopt=adopt, restore=restore, verify=verify)
    operations[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-outcomes-", BASE, "writing_preferences",
           dict(legacy="legacy", pause="active", previous="legacy", adopt="active", restore="legacy", verify="active"),
           stage)

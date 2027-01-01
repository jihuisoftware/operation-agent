"""Read a legacy manuscript, change one field, roll back, then undo without authorizing release."""
from creative_training_rollback import prepare
from package_upgrade import enforce
from version_steps import replay

BASE = "aab061ae01e75d77800aea11545c6f465c52b93f"


def original(store, data):
    from tests.plugins.test_operations_training import act

    prepare(store, data)
    act(store, "submit", version_id=data["version"], cover=data["image"], confirmed=True)
    post, = store.objects("content")
    data["before"] = post
    enforce(not post.get("public_title_mode") and not post.get("work_name"), "旧版稿件已有标题意图")


def update(store, data):
    from plugins.operations import content_library, content_release, content_versions
    from tests.plugins.test_operations_creative_preview import patch

    post = data["before"]
    key = post["id"]
    view = content_library.detail(store, key)
    enforce(view["creative_preview"]["title_mode"] == "legacy", "旧稿未按原标题回读")
    enforce(content_release.manuscript(store, key) == post, "只读预览改写原稿")
    version = store.policy()[0]
    command = patch(post, version, "title", "小手放得真整齐")
    result = content_versions.create(store, key, command)
    enforce(content_versions.create(store, key, command) == result, "改题请求未防重")
    saved = content_release.manuscript(store, key)
    enforce(saved["body"] == post["body"] and saved["asset_ids"] == post["asset_ids"], "修改公开标题改变了图文")
    data["command"] = patch(saved, version, "undo")
    data["public"] = saved["title"]


def downgrade(store, data):
    from plugins.operations import content_library, content_versions

    before = data["before"]
    view = content_library.detail(store, before["id"])
    enforce("creative_preview" not in view, "旧版错误声明新能力")
    enforce(view["content"]["title"] == data["public"] != before["title"], "旧版使用了内部作品名")
    try:
        content_versions.create(store, before["id"], data["command"])
    except ValueError:
        enforce(len(store.objects("content_edit_history")) == 1, "旧版意外写入历史")
    else:
        raise AssertionError("旧版接受了不支持的局部编辑请求")


def undo(store, data):
    from plugins.operations import content_library, content_versions

    before = data["before"]
    key = before["id"]
    options = content_library.detail(store, key)["creative_preview"]
    enforce(options["undo"] == "title" and options["work_name"] == before["title"], "作品名或撤回记录丢失")
    content_versions.create(store, key, data["command"])
    final = content_library.detail(store, key)["content"]
    enforce(all(final[k] == before[k] for k in ("title", "body", "asset_ids", "source_ids", "selected_topic")),
            "恢复后图文或引用与原稿不一致")
    enforce(final["edit_revision"] == 2 and not final.get("release"), "撤回不应丢失审计或恢复排期")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "本地编辑产生了外部操作或许可")


def stage(store, operation, data):
    dict(original=original, update=update, downgrade=downgrade, undo=undo)[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-creative-preview-", BASE, "content_versions",
           dict(original="legacy", update="active", downgrade="legacy", undo="active"), stage)

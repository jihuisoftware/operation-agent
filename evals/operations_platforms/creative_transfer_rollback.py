"""Exercise a photo-bound manuscript, new restore and old reader on separate local profiles."""
import os
from pathlib import Path

from creative_training_rollback import prepare
from package_upgrade import enforce
from version_steps import replay

BASE = "19ee85e35dc28b30b476a91143aa697c939922cb"


def archive():
    return Path.cwd() / "creative.zip"


def draft(store, data):
    from plugins.operations import content_release, content_versions
    from tests.plugins.test_operations_creative_preview import image, patch
    from tests.plugins.test_operations_portable_creative import login
    from tests.plugins.test_operations_training import act

    login(store, "me")
    prepare(store, data)
    act(store, "submit", version_id=data["version"], cover=data["image"], confirmed=True)
    post, = store.objects("content")
    key = post["id"]
    ordered = [data["image"], image(store, "green"), image(store, "red")]
    content_versions.create(store, key, patch(post, store.policy()[0], "asset_ids", ordered))
    current = content_release.manuscript(store, key)
    data.update(key=key, business=store.scope["business_id"], topic=store.scope["id"],
                assets=ordered, title=current["title"], body=current["body"])


def export(store, data):
    from plugins.operations import portable

    result = portable.export_business(store.workspace, data["business"], archive())
    enforce(result["files"] == 3 and portable.verify(archive())["schema"] == 8, "缺少有序配图或创作卡凭据")


def destination():
    from plugins.operations.workspaces import Workspaces

    home = Path.cwd() / "destination"
    home.mkdir(exist_ok=True)
    (home / "config.yaml").write_text("{}")
    os.environ["HERMES_HOME"] = str(home)
    target = Workspaces()
    enforce(target.root.is_relative_to(home), "还原必须使用独立的空配置")
    return target


def reject_old(store, data):
    from plugins.operations import portable

    target = destination()
    before = target.catalog()
    try:
        portable.restore(target, archive())
    except ValueError as error:
        enforce("备份版本" in str(error), "旧版拒绝原因异常")
    else:
        raise RuntimeError("旧版可能丢弃创作卡绑定")
    enforce(target.catalog() == before, "旧版已安装不兼容的业务")


def imported(data):
    return destination().store(data["business"], data["topic"])


def restore(store, data):
    from plugins.operations import content_library, portable
    from plugins.operations.publication_snapshot import asset_bytes
    from tests.plugins.test_operations_portable_creative import login

    target = destination()
    enforce(portable.restore(target, archive())["paused"], "恢复后业务意外启动")
    target.update_state("businesses", data["business"], "resume")
    current = target.store(data["business"], data["topic"])
    login(current, "me")
    assets = current.objects("asset")
    enforce(len(assets) == 3 and not any(row["authorized"] for row in assets), "图片授权沿用旧配置")
    for row in assets:
        view = content_library.detail(current, data["key"])
        enforce("creative_rebind" not in view, "配图授权未齐就可以关联")
        enforce(current.add_asset(row["file"], asset_bytes(row, current), True) == row["id"], "还原配图不匹配")
    enforce("creative_rebind" in content_library.detail(current, data["key"]), "缺少人工关联入口")


def downgrade(store, data):
    from plugins.operations import content_library
    from tests.plugins.test_operations_creative_release import review

    current = imported(data)
    view = content_library.detail(current, data["key"])
    enforce(not view.get("creative_preview") and "creative_rebind" not in view, "旧版不应直接操作创作卡")
    try:
        review(current, view["content"], current.policy()[0])
    except ValueError:
        enforce(not current.objects("content_release"), "旧版恢复了批准")
    else:
        raise RuntimeError("未重新核对账号就可以批准")


def finish(store, data):
    from plugins.operations import content_library, content_release, creative_decisions
    from tests.plugins.test_operations_creative_decisions import confirm
    from tests.plugins.test_operations_creative_release import review
    from tests.plugins.test_operations_portable_creative import login

    current = imported(data)
    key = data["key"]
    login(current, "me")
    request = confirm(content_library.detail(current, key)["creative_rebind"])
    result = creative_decisions.change(current, key, request)
    enforce(creative_decisions.change(current, key, request) == result, "响应丢失导致重复关联")
    post = content_release.manuscript(current, key)
    enforce(post["asset_ids"] == data["assets"] and (post["title"], post["body"]) == (data["title"], data["body"]),
            "图文或顺序发生变化")
    enforce(post["require_operator_release"] and not current.objects("content_release"), "关联自动批准了稿件")
    enforce(review(current, post, current.policy()[0])["reviewer"] == "human", "无法单独进行人工审核")
    with current.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "出现网页任务或写入许可")
    enforce(not any(current.policy()[1]["allowed"].values()), "恢复了外发权限")


STEPS = dict(draft=draft, export=export, reject_old=reject_old, restore=restore, downgrade=downgrade, finish=finish)


def stage(store, operation, data):
    STEPS[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "ops-creative-transfer-", BASE, "portable",
           dict(draft="legacy", export="active", reject_old="legacy", restore="active",
                downgrade="legacy", finish="active"), stage)

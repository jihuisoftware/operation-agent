"""Exercise a single private workbook through legacy and multi-image handoff contracts."""
from creative_training_rollback import prepare
from package_upgrade import enforce
from version_steps import replay

BASE = "49d827c8e6b993ba5be5a57d37c3711e110ff608"


def legacy(store, data):
    from plugins.operations.training import book

    prepare(store, data)
    enforce("image_limit" not in book.catalog(store, "xiaohongshu"), "旧版本不应声明多图能力")


def select(store, data):
    from tests.plugins.test_operations_training_images import command, image

    order = [image(store, "green"), data["image"], image(store, "blue")]
    data["order"] = order
    data["submission"] = command(store, data["version"], order)


def reject(store, data):
    from plugins.operations.training import service

    try:
        service.mutate(store, data["submission"])
    except ValueError as exc:
        enforce("训练操作" in str(exc), "旧版未按不支持的操作处理")
    else:
        raise AssertionError("旧版接受了多图请求")
    enforce(not store.objects("content"), "旧版静默丢失配图")


def submit(store, data):
    from plugins.operations.training import service

    page = service.mutate(store, data["submission"])
    data["revision"] = page["stamp"]
    data["post"] = page["sessions"][0]["versions"][0]["handoff"]
    inspect(store, data)


def inspect(store, data):
    from plugins.operations import content_library

    saved, = store.objects("content")
    enforce(saved["id"] == data["post"] and saved["asset_ids"] == data["order"], "稿件数量或配图顺序不一致")
    enforce(saved["selected_topic"]["creative_brief"] == data["card"], "创作卡或实拍约束丢失")
    detail = content_library.detail(store, saved["id"])["content"]
    enforce(detail["asset_ids"] == data["order"] and detail["require_operator_release"], "回读时缺少图片或人工审核")
    enforce(not detail["release"], "配图时擅自安排了发布")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "送审产生了外部操作")


def again(store, data):
    from plugins.operations.training import service

    result = service.mutate(store, data["submission"])
    enforce(result["stamp"] == data["revision"], "回放后修改了工作簿")
    inspect(store, data)


def stage(store, operation, data):
    stages = dict(legacy=legacy, select=select, reject=reject, submit=submit, inspect=inspect, again=again)
    stages[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-training-images-", BASE, "training.submission",
           dict(legacy="legacy", select="active", reject="legacy", submit="active", inspect="legacy", again="active"), stage)

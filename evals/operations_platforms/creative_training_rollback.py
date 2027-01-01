"""Reopen a photo-bound training exercise across upgrades without weakening review."""
from pathlib import Path
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "f0913d7538d70da5223583b26c80b5eac8dd6f90"
SITE = "xiaohongshu"


def prepare(store, data):
    from pytest import MonkeyPatch

    from plugins.operations import model
    from plugins.operations.training import service
    from tests.plugins.test_operations_creative_training import approved_image, example, launch, lock, seed, start

    with MonkeyPatch.context() as changes:
        example(Path.cwd(), changes, factory=lambda path, mp: seed(store, mp))
        image = approved_image(store)
        topic = lock(store, image)
        request = start(launch(store))
        answer = dict(versions=[dict(title="喝水也认真", body="两只小爪子排得好整齐。")])
        with patch.object(model, "generate", return_value=answer):
            result = service.mutate(store, request)
    data.update(version=result["selected"], request=request, image=image, card=topic["creative_brief"])


def downgrade(store, data):
    from plugins.operations.training import book
    from tests.plugins.test_operations_training import act

    enforce(not book.catalog(store, SITE)["sessions"], "旧版把带创作卡的稿件当成普通试写")
    try:
        act(store, "submit", version_id=data["version"], cover=data["image"], confirmed=True)
    except ValueError:
        enforce(not store.objects("content"), "旧版生成了无约束稿件")
    else:
        raise AssertionError("旧版接受了创作卡送审")
    data["plain"] = act(store, "paste", scene="日常记录", title="小事", body="窗外的花开了。")["selected"]


def upgrade(store, data):
    from plugins.operations import model
    from plugins.operations.training import service
    from tests.plugins.test_operations_training import act

    with patch.object(model, "generate", side_effect=AssertionError("重复试写")):
        result = service.mutate(store, data["request"])
    enforce(result["selected"] == data["version"], "历史请求未找回原版本")
    versions = {v["id"] for s in result["sessions"] for v in s["versions"]}
    enforce(versions == {data["plain"], data["version"]}, "升降级丢失了练习")
    act(store, "submit", version_id=data["version"], cover=data["image"], confirmed=True)


def inspect_review(store, data):
    post, = store.objects("content")
    enforce(post["selected_topic"]["creative_brief"] == data["card"], "送审丢失原始创作卡")
    enforce(post["state"] == "pending_review" and post["require_operator_release"], "未保留人工审核")
    enforce(not store.objects("content_release"), "意外授权外发")


def finish(store, data):
    from plugins.operations import portable, workspaces
    from tests.plugins.test_operations_training import act

    act(store, "submit", version_id=data["version"], cover=data["image"], confirmed=True)
    inspect_review(store, data)
    archive = Path.cwd() / "creative-training.zip"
    portable.export_business(store.workspace, store.scope["business_id"], archive)
    fresh = workspaces.Workspaces(Path.cwd() / "restored")
    portable.restore(fresh, archive)
    restored = fresh.store(store.scope["business_id"], store.scope["id"])
    enforce(not restored.objects("writing_training") and not restored.objects("content_release"),
            "迁移带入了私有训练或发布许可")


def stage(store, operation, data):
    actions = dict(prepare=prepare, downgrade=downgrade, upgrade=upgrade, inspect_review=inspect_review, finish=finish)
    actions[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-creative-training-", BASE, "training.service",
           dict(prepare="active", downgrade="legacy", upgrade="active", inspect_review="legacy", finish="active"), stage)

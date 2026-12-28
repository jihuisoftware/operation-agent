"""Exercise a real proposed topic across versions with an isolated, local model boundary."""
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import HTTPException

from package_upgrade import enforce
from topic_feedback_rollback import audit, review, revoke, seed
from version_steps import replay

BASE = "52f59fa6d45c98f0744080312b79fc9127bcdb17"
PLATFORM = "xiaohongshu"
TEXT = "只供训练室使用的合成试稿。"


def denied(operation, body):
    try:
        operation(body)
    except HTTPException as exc:
        enforce(exc.status_code in (400, 409), "交接的拒绝状态错误")
        return
    raise AssertionError("过期或不支持的交接不应继续")


def previous(store, data):
    from plugins.operations.dashboard import topics_api

    seed(store, data)
    review(store, data)
    enforce("trial" not in topics_api.topics_catalog()["candidates"][0], "旧版不应声明新能力")


def prepare(store, data):
    from plugins.operations.dashboard import topics_api, training_api

    menu = topics_api.topics_catalog()
    row, = menu["candidates"]
    ref = row["trial"]
    preview = topics_api.preview_training(ref)
    item, = preview["items"]
    data["selection"] = dict(platform=PLATFORM, proposal=ref, selection=[dict(id=item["id"], ticket=item["ticket"])])
    exercise = training_api.prepare(data["selection"])
    enforce(exercise["proposal"]["title"] == row["title"], "选题与试写要求不一致")
    evidence, = exercise["selection"]
    enforce(item["excerpt"] == evidence["excerpt"] and item["shortened"], "带入了错误的原文版本")
    data["body"] = dict(action="topic_trial", proposal=ref, mode="自由试写", seed=row["title"], platform=PLATFORM,
                        version_id="", request_id="local-trial", stamp=exercise["stamp"], scope=exercise["scope"],
                        sources=[item["id"]], source_editions={item["id"]: evidence["signature"]})
    enforce(not store.objects("writing_training"), "只读核对创建了练习")


def downgrade(store, data):
    from plugins.operations import model
    from plugins.operations.dashboard import training_api

    with patch.object(model, "generate", side_effect=AssertionError("旧版不应自动试写")):
        denied(training_api.prepare, data["selection"])
        denied(training_api.change, data["body"])
    enforce(not store.objects("writing_training"), "旧版接收了新请求")


def generate(store, data):
    from plugins.operations import model
    from plugins.operations.dashboard import training_api

    def respond(_store, _policy, _day, _instructions, context, **options):
        enforce(options["manual"] and options["evidence_only"], "意外的正式写作")
        enforce(context["任务"] == data["body"]["seed"] and len(context["资料"]) == 1, "没有按选题带入原文")
        enforce(data["body"]["proposal"]["review"] not in str(context), "内部凭据不应进入模型请求")
        return {"versions": [{"title": "试写厨房改造", "body": TEXT}]}

    with patch.object(model, "generate", side_effect=respond) as transport:
        result = training_api.change(data["body"])
        data["version"] = result["selected"]
        enforce(bool(data["version"]) and transport.call_count == 1, "试写未完成或生成了额外请求")
    data["revision"] = result["stamp"]


def older(store, data):
    from plugins.operations import model
    from plugins.operations.dashboard import training_api

    with patch.object(model, "generate", side_effect=AssertionError("旧版重复调用模型")):
        result = training_api.change(data["body"])
    enforce(result["selected"] == data["version"], "旧版未找回已完成的试写")
    revoke(store, data)


def finish(store, data):
    from plugins.operations import model, portable, workspaces
    from plugins.operations.dashboard import topics_api, training_api

    audit(store, data)
    with patch.object(model, "generate", side_effect=AssertionError("失效后仍然发起了新试写")):
        denied(topics_api.preview_training, data["body"]["proposal"])
        denied(training_api.prepare, data["selection"])
        denied(training_api.change, dict(data["body"], request_id="second", stamp=data["revision"]))
        saved = training_api.change(data["body"])
    trial, = saved["sessions"]
    enforce(trial["links"] == data["body"]["source_editions"] and saved["selected"] == data["version"],
            "反馈撤回后原试写或版本依据丢失")
    enforce(all(data["body"]["proposal"]["review"] not in str(item) for item in saved["sessions"]),
            "审批凭据留在私有练习")
    enforce(not store.objects("source_pin"), "试写擅自加入长期素材")
    archive = Path.cwd() / "topic-training.zip"
    portable.export_business(store.workspace, store.scope["business_id"], archive)
    with ZipFile(archive) as content:
        manifest = json.loads(content.read("manifest.json"))
    enforce(TEXT not in str(manifest) and data["body"]["proposal"]["review"] not in str(manifest),
            "业务导出携带了私有练习或交接凭据")
    fresh = workspaces.Workspaces(Path.cwd() / "restored")
    portable.restore(fresh, archive)
    restored = fresh.store(store.scope["business_id"], store.scope["id"])
    enforce(not restored.objects("writing_training"), "业务迁移带入未授权的练习")


def stage(store, operation, data):
    operations = dict(previous=previous, prepare=prepare, downgrade=downgrade, generate=generate,
                      older=older, finish=finish)
    operations[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-topic-training-", BASE, "training.service",
           dict(previous="legacy", prepare="active", downgrade="legacy", generate="active",
                older="legacy", finish="active"), stage)

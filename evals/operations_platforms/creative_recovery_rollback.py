"""Interrupt a long-form creative task twice and reopen its real checkpoints across plugin versions."""
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "977520ee6aee8771be59e35bacc2c11f5a25cb3c"


def produce(store, data, expected):
    from plugins.operations import content, content_writer
    from tests.plugins.operations_support import editorial_outline
    from tests.plugins.test_operations_creative_evidence import accepted

    seen = []

    def respond(owner, policy, day, instruction, inputs, **kwargs):
        stage = inputs.get("writing_stage", "review")
        seen.append(stage)
        enforce(seen == expected[:len(seen)], "重复生成或跳过了尚未完成的步骤")
        if data["interrupt"] == stage:
            raise TimeoutError("本地中断演练")
        if stage == "writing_outline":
            enforce(inputs["business_context"]["topic"] == policy["topic"], "设置主题后仍在使用旧名称")
            return editorial_outline(inputs)
        if stage == "writing_draft":
            enforce("小日记" in str(inputs["writing_skill"]["examples"]), "范文丢失")
            return dict(title="喝水也认真", body="喝水时，前爪贴得真整齐。", source_ids=["source"], asset_ids=[])
        return accepted()

    version, policy = store.policy()
    with patch.object(content_writer, "generate", respond), patch.object(content, "generate", respond):
        try:
            result = content.produce_content(store, policy, data["day"], version)
        except TimeoutError as exc:
            enforce(str(exc) == "本地中断演练" and seen == expected, "异常并非预定的中断")
            return
        enforce(not data["interrupt"] and result["ready"] and result["writing_state"] == "reused", "没有恢复原稿")
        enforce(seen == expected, "没有补齐审核")


def outline(store, data):
    from pytest import MonkeyPatch
    from plugins.operations import topics
    from tests.plugins.operations_support import approved_image
    from tests.plugins.test_operations_creative_brief import configure
    from tests.plugins.test_operations_creative_recovery import choose
    from tests.plugins.test_operations_creative_training import seed
    from tests.plugins.test_operations_training import act

    with MonkeyPatch.context() as changes:
        _, policy, day = seed(store, changes)
        configure(store, "example")
        act(store, "library_add", entries=[dict(scene="经验分享", title="小日记", body="只说当时的观察。")])
        candidate = dict(title="喝水的姿势", scene="经验分享", need="记录", source_ids=["source"])
        changes.setattr(topics, "generate", lambda *args, **kwargs: dict(topics=[candidate]))
        topics.generate_topics(store, policy, day, store.policy()[0])
        image = approved_image(store)
        selected = choose(store, "喝水的姿势", image, observation="喝水时两只前爪并拢。")
    data.update(day=day, image=image, card=selected["creative_brief"], interrupt="writing_draft")
    produce(store, data, ["writing_outline", "writing_draft"])
    enforce(len(store.objects("writing_outline")) == 1 and not store.objects("content"), "提纲检查点不正确")


def older(store, data):
    # This version has no form instructions. It must not reuse a plan with different inputs.
    data["interrupt"] = "writing_outline"
    produce(store, data, ["writing_outline"])
    enforce(len(store.objects("writing_outline")) == 1 and not store.objects("content"), "旧版改变了新版提纲")


def write(store, data):
    data["interrupt"] = "review"
    produce(store, data, ["writing_draft", "review"])
    saved, = store.objects("content")
    enforce(saved["review_pending"] and saved["selected_topic"]["creative_brief"] == data["card"], "待检查稿未完整保存")
    data["id"] = saved["id"]


def check(store, data):
    data["interrupt"] = ""
    produce(store, data, ["review"])
    article, = store.objects("content")
    enforce(article["id"] == data["id"] and article["asset_ids"] == [data["image"]], "复检换了稿件或图片")
    enforce(article["require_operator_release"] and article["ready"], "复检不得代替人工确认")
    data["reviewed"] = article


def edit(store, data):
    from plugins.operations import content_release, content_versions

    article = data["reviewed"]
    content_versions.create(store, data["id"], dict(request_id="human-edit", version=store.policy()[0],
                            content_revision=content_release.fingerprint(article), body="两只前爪，整整齐齐。"))


def verify(store, data):
    from plugins.operations import content_recovery

    try:
        content_recovery.save_review(store, store.policy()[0], data["reviewed"], {"pass": True, "reason": "过期结果"})
    except ValueError as exc:
        enforce("稿件已变化" in str(exc), "未按原稿版本核对")
    else:
        raise AssertionError("接受了手改前的检查结果")
    saved, = store.objects("content")
    enforce(saved["body"] == "两只前爪，整整齐齐。" and saved["quality"]["pass"] is None, "手改丢失")
    enforce(saved["selected_topic"]["creative_brief"] == data["card"], "原卡丢失")
    enforce(len(store.objects("writing_outline")) == 1 and not store.objects("content_release"), "检查点重复或意外排期")


def stage(store, operation, data):
    dict(outline=outline, older=older, write=write, check=check, edit=edit, verify=verify)[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-creative-resume-", BASE, "content_writer",
           dict(outline="active", older="legacy", write="active", check="active", edit="legacy", verify="active"), stage)

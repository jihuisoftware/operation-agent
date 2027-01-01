"""A reversible refusal must remain unavailable to an older approval or distribution client."""
from creative_preview_rollback import original
from package_upgrade import enforce
from version_steps import replay

BASE = "3c58ff517bc3274fd8408dd301813c4a1959c145"


def decline(store, data):
    from plugins.operations import content_library, creative_decisions
    from tests.plugins.test_operations_creative_decisions import confirm

    key = data["before"]["id"]
    data["command"] = confirm(content_library.detail(store, key)["decision_offer"])
    data["receipt"] = creative_decisions.change(store, key, data["command"])
    enforce(data["receipt"]["state"] == "declined", "未保留本篇决定")


def denied(operation, *args):
    try:
        operation(*args)
    except ValueError:
        return
    raise AssertionError("旧客户端不应接收暂不发稿件")


def old_client(store, data):
    from plugins.operations import content_library, content_release, site_manuscript

    key = data["before"]["id"]
    version, policy = store.policy()
    enforce(not content_library.listing(store, compact=True, filter="drafts")["content"], "旧版仍列出待审稿件")
    denied(content_release.manuscript, store, key)
    denied(content_release.review, store, key, dict(version=version, expected_revision=0,
           content_revision=content_release.fingerprint(data["before"])))
    with store.connection() as db:
        denied(site_manuscript.edition, store, db, key, version, policy)
    enforce(not store.objects("content_release"), "旧版恢复了排期")


def recover(store, data):
    from plugins.operations import creative_decisions
    from tests.plugins.test_operations_creative_decisions import confirm

    key = data["before"]["id"]
    enforce(creative_decisions.change(store, key, data["command"]) == data["receipt"], "回放改变了原决定")
    item, = creative_decisions.listing(store)["items"]
    data["restore"] = confirm(item["decision_offer"])
    data["restored"] = creative_decisions.change(store, key, data["restore"])


def inspect(store, data):
    from plugins.operations import content_release

    before = data["before"]
    post, = store.objects("content")
    enforce(content_release.fingerprint(post) != content_release.fingerprint(before), "恢复后旧审核仍有效")
    enforce(all(before[k] == post[k] for k in ("id", "title", "body", "asset_ids", "source_ids", "selected_topic")),
            "原稿或依据发生变化")
    enforce(post["require_operator_release"] and not post.get("automatic_review"), "恢复后缺少人工审核")
    enforce(not store.objects("content_release"), "恢复擅自安排了发布")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "出现外部操作或授权")


def finish(store, data):
    from plugins.operations import creative_decisions

    result = creative_decisions.change(store, data["before"]["id"], data["restore"])
    enforce(result == data["restored"] and not creative_decisions.listing(store)["items"], "恢复请求重复生效")
    inspect(store, data)


def stage(store, operation, data):
    operations = dict(original=original, decline=decline, old_client=old_client, recover=recover, inspect=inspect, finish=finish)
    operations[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-creative-decision-", BASE, "content_library",
           dict(original="legacy", decline="active", old_client="legacy", recover="active", inspect="legacy",
                finish="active"), stage)

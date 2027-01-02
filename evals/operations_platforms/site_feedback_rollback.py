"""Verify published-work feedback across a change of comparison rules and a rollback."""
from distribution_sample import seed
from package_upgrade import enforce
from version_steps import replay

BASE = "82de8c419a774e9b036548f22ba88be0009d22dc"
STAGES = dict(original="legacy", upgrade="active", rollback="legacy", resume="active")


def stage(store, operation, data):
    from plugins.operations import topic_feedback as feedback
    from plugins.operations.workspace_resources import withdraw_asset
    from tests.plugins.test_operations_scheduled_inboxes import observe
    from tests.plugins.test_operations_site_topic_feedback import choose, history, publish

    if operation == "original":
        _, data["image"] = seed(store)
        store.claim("desk", busy=True, web_protocol=1)
        observe(store, "douyin")
        publish(store, "douyin")
        history(store, [9, 0, 80, 50, 4], roots={1: "same", 2: "same"})
        current = feedback.catalog(store)["items"][0]
        chosen = choose(store, current, "auto_likes")["items"][0]
        enforce(chosen["comparison"]["median"] == 50, "未复现基线重复计入同一原稿")
        data.update(old=feedback.attach(store, [], [])[0], revision=chosen["revision"])
    elif operation == "upgrade":
        current = feedback.catalog(store)["items"][0]
        comparison = current["comparison"]
        enforce([r["value"] for r in comparison["peers"]] == [0, 50, 4], "基线顺序或独立性不符")
        enforce(comparison["median"] == 4 and current["revision"] == data["revision"], "对比失效或改写了用户选择")
        with store.connection() as db:
            enforce(not feedback.current(store, db, data["old"]), "原重复对比仍可使用")
        data["new"], notes = feedback.attach(store, [], [])
        enforce(notes == [dict(title="春茶", platform="抖音", next_topic="继续深挖")], "对比方向或模型输入不符")
    elif operation == "rollback":
        current = feedback.catalog(store)["items"][0]
        enforce(current["revision"] == data["revision"], "历史方向版本已变化")
        choose(store, current, "")
    else:
        enforce(feedback.attach(store, [], []) == ([], []), "回退时撤销的反馈重新生效")
        current = feedback.catalog(store)["items"][0]
        choose(store, current, "auto_likes")
        with store.connection() as db:
            enforce(not feedback.current(store, db, data["new"]), "重新选择后复用了旧依据")
        refs, _ = feedback.attach(store, [], [])
        enforce(bool(refs), "重新选择没有产生新依据")
        withdraw_asset(store, data["image"])
        enforce(not feedback.catalog(store)["items"], "已撤回配图的原稿仍参与对比")
        with store.connection() as db:
            enforce(not feedback.current(store, db, refs), "已失效的自动方向仍有效")
    releases = store.objects("site_release")
    enforce(len(releases) == 5 and all(row["state"] == "published" for row in releases), "历史分发记录被改动")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM write_permits WHERE operation='site.publish'").fetchone()[0] == 5,
                "选题反馈触发额外提交许可")
        enforce(db.execute("SELECT sum(amount) FROM directory.charges WHERE kind='publish'").fetchone()[0] == 5,
                "选题反馈产生额外额度记录")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-site-feedback-", BASE, "site_topic_feedback", STAGES, stage)

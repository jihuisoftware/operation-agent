"""Run old and current feedback workflows in separate processes against one disposable topic."""

from datetime import UTC, date, datetime, timedelta

from package_upgrade import enforce
from version_steps import replay

BEFORE_CORRECTIONS = "71a870ce8048749f2f0de79fc0c35f006f56d035"


def point(store, day, name, post, hour, value):
    from plugins.operations import service

    return service.add_record(
        store,
        "metric",
        dict(
            id=name,
            name="有效咨询",
            definition="新增咨询",
            platform="forum",
            account_id="门店",
            content_id=name,
            source="演练",
            window_hours=24,
            unit="次",
            day=day,
            publication_id=post,
            observed_at=f"{day}T{hour:02d}:00:00Z",
            value=value,
        ),
    )


def one(store, kind):
    from plugins.operations.operator_memory import records

    with store.workspace.connection() as db:
        (row,) = records(db, store.scope["business_id"], kind)
    return row


def choose(store, row, action, **params):
    from plugins.operations import operator_memory

    return operator_memory.decide(
        store,
        "experience",
        row["id"],
        dict(
            epoch=store.scope["run_epoch"],
            revision=row["revision"],
            action=action,
            **params,
        ),
    )


def recalled(store, day):
    from plugins.operations.operator_memory import retrieve

    return bool(retrieve(store, day, "有效咨询", platform="forum"))


def isolated_strategy(store, data, *, initial):
    from plugins.operations import business_strategy, workspaces
    from plugins.operations.policy import local_day

    # A second database has no review, lesson or weekly decision that could
    # incidentally invalidate its cached topic strategy.
    directory = workspaces.Workspaces(store.workspace.root / "strategy")
    other = directory.store()
    if initial:
        version, policy = other.policy()
        policy.update(enabled=True, topic="单独经营数据", goal="咨询变化", timezone="UTC")
        policy["modules"]["content"] = True
        other.configure(policy, version)
        now = datetime.now(UTC)
        today = local_day(policy, now)
        data["strategy_day"] = today
        point(other, today, "initial", "entry", 8, 10)
    else:
        today = data["strategy_day"]
        now = datetime.fromisoformat(today + "T12:00:00+00:00")
        enforce(not business_strategy.context(other, today), "升级后仍沿用旧的经营重点")
    catalog = directory.catalog()
    business_strategy.coordinate(directory, catalog, catalog["topics"], now)
    strategy = business_strategy.context(other, today)
    expected = 10 if initial else 3
    enforce(strategy["topics"][0]["signals"][0]["value"] == expected, "未按当前咨询数制定经营重点")
    if initial:
        point(other, today, "update", "entry", 9, 3)


def seed(store, data):
    from plugins.operations import feedback, operator_experiments
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(enabled=True, topic="回访", goal="核对营业数据")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    day = (date.fromisoformat(local_day(policy)) - timedelta(days=1)).isoformat()
    ref = point(store, day, "original", "post-a", 8, 8)
    point(store, day, "other", "post-b", 8, 2)
    report = feedback.review(store, day)
    chosen = choose(store, one(store, "experience"), "adopt")
    with store.connection() as db:
        operator_experiments.weekly(
            store,
            db,
            day,
            store.objects("metric"),
            dict(
                judgment="初期增加",
                next_action="继续回访",
                reconsider_if="样本变化",
                metric_ids=[ref],
            ),
        )
    enforce(recalled(store, day) and one(store, "weekly")["judgment"] == "初期增加", "未建立可用建议")
    data.update(day=day, chosen=chosen, report=report, policy=store.policy()[0])
    point(store, day, "correction", "post-a", 9, 0)
    isolated_strategy(store, data, initial=True)
    deleted = prior_removal(store)
    point(deleted, day, "first", "x", 8, 6)
    point(deleted, day, "second", "y", 8, 3)
    feedback.review(deleted, day)
    data["old_removal"] = choose(deleted, one(deleted, "experience"), "remove")


def prior_removal(store):
    from plugins.operations.workspaces import Workspaces

    return Workspaces(store.workspace.root / "pre-deleted").store()


def upgrade(store, data):
    from plugins.operations import operator_experiments
    from plugins.operations.learning import daily_comparisons

    isolated_strategy(store, data, initial=False)
    enforce(one(prior_removal(store), "experience") == data["old_removal"], "升级更改了用户原有删除决定")
    day = data["day"]
    current = one(store, "experience")
    enforce(current.get("unverified_metric") and not recalled(store, day), "升级后仍采用已更正的日报经验")
    enforce(current["revision"] == data["chosen"]["revision"] + 1, "初次更正次数有误")
    enforce(one(store, "weekly").get("superseded"), "旧版补录未使原周判断失效")
    enforce("初期增加" not in str(operator_experiments.report_lines(store, day)), "失效建议仍进入复盘")
    check = daily_comparisons.preview(store, current["id"], current["revision"])
    enforce("2次" in check["text"], "新排序不符")
    refreshed = choose(store, current, "refresh_metrics", comparison=check["comparison"])
    enforce(refreshed["status"] == "observing", "继承了原采纳决定")
    data["chosen"] = choose(store, refreshed, "adopt")


def rollback(store, data):
    from plugins.operations import feedback

    enforce(one(store, "weekly")["judgment"] != "初期增加", "回退后旧周判断恢复")
    enforce(recalled(store, data["day"]), "已确认的新判断被丢弃")
    point(store, data["day"], "repeat", "post-b", 8, 2)
    feedback.review(store, data["day"])
    enforce(one(store, "experience") == data["chosen"], "旧版重复出报改变了原选择")
    deleted = prior_removal(store)
    point(deleted, data["day"], "third", "y", 9, 7)
    feedback.review(deleted, data["day"])
    enforce(one(deleted, "experience") == data["old_removal"], "升级前已删除的经验被旧版重新创建")


def unchanged(store, data):
    enforce(one(store, "experience") == data["chosen"], "相同记录导致经验变更")


def correct_again(store, data):
    point(store, data["day"], "second-change", "post-b", 10, 19)


def verify(store, data):
    from plugins.operations import feedback
    from plugins.operations.learning import daily_comparisons

    current = one(store, "experience")
    enforce(current["status"] == "adopted" and not recalled(store, data["day"]), "再升级未停用失效判断")
    enforce(current["revision"] == data["chosen"]["revision"] + 1, "有重复处理或漏处理")
    preview = daily_comparisons.preview(store, current["id"], current["revision"])
    enforce("19次" in preview["text"], "再升级未发现补录")
    feedback.review(store, data["day"])
    enforce(one(store, "experience") == current, "重复学习同一观察日")
    enforce(store.policy()[0] == data["policy"], "规则版本变化")
    (raw,) = store.objects("review", data["day"])
    enforce(raw["suggestions"] == data["report"]["suggestions"], "原始复盘被覆盖")
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "产生了外部动作",
        )


def remove(store, data):
    data["removed"] = choose(store, one(store, "experience"), "remove")


def repeat_removed(store, data):
    from plugins.operations import feedback

    point(store, data["day"], "after-removal", "post-a", 12, 23)
    feedback.review(store, data["day"])
    enforce(one(store, "experience") == data["removed"], "已删除的经验因再次出报而恢复")


steps = {
    f.__name__: f for f in (seed, upgrade, rollback, unchanged, correct_again, verify, remove, repeat_removed)
}


def stage(store, operation, data):
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    steps.update(reopen=verify, check_removed=repeat_removed)
    replay(
        __file__,
        "operations-metric-rollback-",
        BEFORE_CORRECTIONS,
        "feedback",
        {
            "seed": "legacy",
            "upgrade": "active",
            "rollback": "legacy",
            "unchanged": "active",
            "correct_again": "legacy",
            "verify": "active",
            "reopen": "active",
            "remove": "active",
            "repeat_removed": "legacy",
            "check_removed": "active",
        },
        stage,
    )

"""Exercise a real pre-protection reader on a topic with a disputed trial."""
from datetime import UTC, datetime
from pathlib import Path


def check_page(store, changed, *, relearn=False):
    from plugins.operations import article_sources, search_lessons, workspace_broker
    from upgrade_articles import PATH, learn

    if changed or relearn:
        call, search, _ = learn(store, "")
    else:
        scope = store.scope
        workspace_broker.poll(store.workspace, scope["account"], "local-fixture", True, read_protocol=2)
        item, = search_lessons.catalog(store)["items"]
        context = dict(account=scope["account"], epoch=scope["run_epoch"], worker="local-fixture", site=item["site"])
        status = search_lessons.request(store, dict(context, action="status"))

        def call(action, **fields):
            return search_lessons.request(store, dict(context, action=action, revision=status["revision"],
                **({"session":status["session"]} if action == "begin" or action.startswith("article_") else {}), **fields))

        search = call("begin", mode="search", keyword="复查", guard_version=1)["attempt"]
        for phase in ("navigate", "observe"):
            call("gate", phase=phase, attempt=search)
        call("finish", attempt=search, ids=["post_first"])
    draft, = store.objects("platform_draft")
    attempt = call("article_begin", mode="read", path=PATH, search=search)["attempt"]
    digest = article_sources.fingerprint(dict(path=PATH, title=draft["title"],
                                             text=draft["body"] + ("不同" if changed else "")))
    preview = call("article_finish", search=search, attempt=attempt, layout="article", digest=digest)
    return call("article_compare", search=search, path=PATH, preview=preview["preview"])["web_check"]["state"]


def transfer(store, workspace, enforce, day):
    from plugins.operations import operator_planning, portable

    business = store.scope["business_id"]
    path = Path.cwd() / "trial-protection.zip"
    portable.export_business(store.workspace, business, path)
    # Older preview packages carry only the dispute. Recent exporters also
    # retain the independent, completed handoff in the existing v5 ledger.
    schema = portable.verify(path)["schema"]
    enforce(schema in (4, 5), "未保留样稿差异")
    directory = workspace(Path.cwd() / "trial-restored")
    enforce(portable.restore(directory, path)["paused"], "恢复时自动启动了业务")
    restored = directory.store(business, store.scope["id"])
    with restored.connection() as db:
        enforce(not db.execute("SELECT 1 FROM directory.search_lessons").fetchone(), "迁移了网站授权")
        if schema == 5:
            enforce(db.execute("SELECT count(*) FROM directory.transfer_effects WHERE operation='trial_handoff' "
                               "AND state='applied'").fetchone()[0] == 1, "迁移时漏掉了已登记交接")
        enforce(not restored.objects("trial_handoff"), "交接操作权限随争议一起恢复")
    enforce(not any(restored.policy()[1]["allowed"].values()), "恢复时启用了外发")
    directory.update_state("businesses", business, "resume")
    restored = directory.store(business, store.scope["id"])
    enforce(not operator_planning.inputs(restored, day)[2], "恢复后争议指标已生效")
    version, policy = restored.policy()
    restored.configure({**policy, "enabled": True, "paused": False}, version)
    enforce(check_page(restored, False, relearn=True) == "same", "新窗口无法重新核对原稿")
    values = sorted(row["value"] for row in operator_planning.inputs(restored, day)[2])
    enforce(values == [4, 7], "新主题核对后读数未恢复")
    with restored.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands "
                               "UNION ALL SELECT 1 FROM write_permits").fetchone(), "恢复时取得写权限")
    print("transfer: paused, no authority, two readings only after new search and article trials")


def exercise(stage, workspace, enforce):
    if stage == "seed":
        return
    from plugins.operations import business_strategy, operator_memory, operator_planning
    from plugins.operations.policy import local_day

    directory = workspace(Path.cwd() / "trial-isolation")
    store = directory.store()
    business = store.scope["business_id"]
    if stage == "upgrade":
        from trial_web import seed
        from upgrade_articles import ORIGIN, PATH
        version, policy = store.policy()
        policy.update(enabled=True, paused=False, topic="公开演练", goal="保留资料")
        policy["modules"].update(content=True, research=True)
        store.configure(policy, version)
        seed(store, ORIGIN, PATH)
        catalog = directory.catalog()
        business_strategy.coordinate(directory, catalog, catalog["topics"], datetime.now(UTC))
        enforce(check_page(store, True) == "different", "未发现试稿差异")

    receipt, = store.objects("platform_receipt")
    day = local_day(store.policy()[1])
    if stage == "rollback":
        before, = store.objects("metric")
        store.put("metric", dict(day=day, name="咨询", definition="到店咨询", unit="次",
            content_id=before["content_id"], value=4, account_id="demo", platform=before["platform"],
            source=receipt["url"], window_hours=24), "metric:rollback")
        with directory.connection() as db:
            weeks = operator_memory.records(db, business, "weekly")
        messages = []
        if operator_planning.inputs(store, day)[2]:
            messages.append("争议读数仍进入旧版计划")
        if business_strategy.context(store, day).get("topics"):
            messages.append("旧版沿用先前跨主题策略")
        if any(row.get("next_action") == "持续观察" for row in weeks):
            messages.append("旧版仍能采用停用的周建议")
        enforce(not messages, "，".join(messages))
        print("rollback: no disputed readings, cached strategy or active weekly advice")
    if stage == "return":
        enforce(not operator_planning.inputs(store, day)[2], "重新升级后旧读数提前恢复")
        transfer(store, workspace, enforce, day)
        enforce(check_page(store, False) == "same", "复核未通过")
        metrics = operator_planning.inputs(store, day)[2]
        enforce(sorted(row["value"] for row in metrics) == [4, 7], "原指标或旧版补录没有恢复")
        with directory.connection() as db:
            week, = operator_memory.records(db, business, "weekly")
            enforce(week["superseded"] and week["next_action"] == "持续观察", "原判断丢失或被重新启用")
        print("return: two readings after exact recheck, original advice retained as history")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "产生了额外动作")

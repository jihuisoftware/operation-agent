"""Check teaching, outstanding previews and duplicate guards across draft field versions."""

from package_upgrade import enforce
from version_steps import replay

BEFORE_LABELS = "2493d97ff9e380e471a72aceb31360796227f36c"
WORKER = "offline-window"
OLD = dict(path="/drafts/new", title="title", body="body", order="title-first")
LABELS = dict(OLD, title="semantic", body="semantic", field_digest="a" * 64)


def seed(store):
    from plugins.operations import login_status, manual_platforms, readiness

    version, policy = store.policy()
    policy["modules"].update(research=True, content=True)
    store.configure(dict(policy, enabled=True, topic="门店", goal="体验草稿"), version)
    site = manual_platforms.change(
        store.workspace,
        dict(
            action="add_platform",
            business_id=store.scope["business_id"],
            account_id=store.scope["account"],
            name="演练站",
            url="https://editor.invalid/",
        ),
    )["manual_platforms"][0]["id"]
    store.claim(WORKER, busy=True)
    login_status.observe(
        store, dict(worker=WORKER, platform=site, state="logged_in", account_id="local-person")
    )
    readiness.takeover(store, WORKER, True)
    store.put(
        "content",
        dict(
            title="营业时间",
            body="周六十点开门",
            source_ids=[],
            authorship=dict(kind="human_original", declared=True),
        ),
    )
    return site


def client(store, site, active):
    from plugins.operations import web_automation, web_draft_lessons

    store.claim(WORKER, busy=True)
    binding = dict(worker=WORKER, site=site, version=store.policy()[0], local=True)
    access = web_automation.manual_context(store, binding, local=True)
    enforce((access.get("draft_semantic") == 1) == active, "草稿字段能力声明错误")
    enforce((access.get("draft_locate") == 1) == active, "字段定位能力声明错误")
    enforce((access.get("draft_library") == 1) == active, "草稿管理能力声明错误")
    enforce((access.get("draft_history") == 1) == active, "填写记录能力声明错误")

    def call(action, rule, sample=1, prior=None, **extra):
        body = dict(
            binding,
            principal=web_automation.digest("local-person"),
            generation=access["generation"],
            sample=web_automation.digest(sample),
            action=action,
            **extra,
        )
        if rule is not None:
            body["rule"] = rule
        if prior:
            body.update(review=prior["review"], issued=prior["issued"])
        return web_draft_lessons.handle(store, body)

    return call


def compare(call, rule, first):
    for sample in (first, first + 1):
        state = call("verify", rule, sample, call("inspect", rule, sample))
        enforce(state["can_compare"] == (sample == first + 1), "没有重新完成两次独立验证")
    return call("compare", rule, prior=call("inspect", rule))


def old_preview(store, data):
    data["site"] = seed(store)
    call = client(store, data["site"], False)
    call("adopt", OLD, prior=call("inspect", OLD))
    data["old"] = compare(call, OLD, 2)
    choice = dict(option=data["old"]["drafts"][0]["option"], limits={"title": -1, "body": -1})
    preview = call("preview", OLD, prior=data["old"], **choice)
    data["consent"] = dict(choice, accept_autosave=True, ticket=preview["ticket"])


def deny(call, action, rule, **args):
    try:
        call(action, rule, **args)
    except ValueError:
        return
    raise AssertionError("跨版本使用了过期或不支持的字段确认")


def teach_labels(store, data):
    call = client(store, data["site"], True)
    sample = call("inspect", LABELS, 4)
    marker = call("locate", LABELS, 4, sample)
    enforce(set(marker) == {"expires"}, "标出字段产生了新的确认信息")
    drift = call("verify", LABELS, 4, sample)
    enforce(drift["state"]["blocked"], "未冻结旧版式")
    deny(call, "locate", LABELS, sample=4, prior=sample)
    adopted = call("adopt", LABELS, 4, drift)
    enforce(adopted["state"]["previous"] == OLD, "旧示范丢失")
    compare(call, LABELS, 5)
    deny(call, "fill", OLD, prior=data["old"], **data["consent"])


def downgrade(store, data):
    call = client(store, data["site"], False)
    deny(call, "inspect", LABELS)
    old = call("inspect", OLD)
    deny(call, "locate", OLD, prior=old)
    enforce(not old["can_compare"], "旧版自动取得填写权限")
    deny(call, "fill", OLD, prior=data["old"], **data["consent"])


def interrupted(store, data):
    call = client(store, data["site"], True)
    sample = call("inspect", LABELS, 7)
    view = call("compare", LABELS, 7, sample)
    choice = dict(option=view["drafts"][0]["option"], limits={"title": -1, "body": -1})
    preview = call("preview", LABELS, 7, view, **choice)
    # Stop after consuming the grant. There is no guest and no delivery.
    call("fill", LABELS, 7, view, accept_autosave=True, ticket=preview["ticket"], **choice)


def restore_rule(store, data):
    call = client(store, data["site"], False)
    prior = call("inspect", OLD, 8)
    state = call("restore", OLD, 8, prior)
    enforce(state["state"]["passes"] == 0, "回退规则时沿用了验证")
    view = compare(call, OLD, 9)
    enforce(view["drafts"][0]["transfer"] == "uncertain", "旧版漏掉待核对记录")
    deny(call, "fill", OLD, prior=data["old"], **data["consent"])


def audit(store, data):
    call = client(store, data["site"], True)
    history = call("history", None, 17, page=1, uncertain_only=True)
    enforce(history == data["original_history"], "回退、删除和重学后填写记录已变化")
    (row,) = call("compare", OLD, 11, call("inspect", OLD, 11))["drafts"]
    enforce(row["transfer"] == "uncertain" and "option" not in row, "重新升级后允许重复填写")
    with store.connection() as db:
        enforce(
            db.execute("SELECT count(*) FROM directory.web_draft_transfers").fetchone()[0] == 1,
            "尝试次数错误",
        )
        enforce(
            not db.execute(
                "SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "生成了外部动作",
        )


def retire(store, data):
    call = client(store, data["site"], True)
    history = call("history", None, 13, page=1, uncertain_only=True)
    enforce(history["total"] == history["uncertain"] == 1, "回退后待核对记录遗漏")
    (entry,) = history["items"]
    enforce(entry["transfer"] == "uncertain" and not entry["public_check"], "中断误作已完成")
    data["original_history"] = history
    data["before_pause"] = call("inspect", OLD, 12)
    view = call("library", None, 13)
    (rule,) = view["items"]
    result = call("pause_draft", None, 13, issued=view["issued"], review=rule["pause"], channel="draft")
    (stopped,) = result["items"]
    enforce(stopped["blocked"] and "pause" not in stopped, "停用未生效")
    data["erase"] = dict(issued=result["issued"], review=stopped["erase"], channel="draft")


def check_paused(store, data):
    call = client(store, data["site"], False)
    deny(call, "library", None)
    deny(call, "history", None, page=1, uncertain_only=False)
    current = call("inspect", OLD, 12)
    enforce(current["state"]["blocked"] and not current["can_compare"], "旧版恢复了已停用的规则")
    deny(call, "compare", OLD, sample=12, prior=data["before_pause"])
    data["paused_review"] = current


def erase(store, data):
    call = client(store, data["site"], True)
    enforce(not call("erase_draft", None, 13, **data["erase"])["items"], "原规则仍然存在")
    deny(call, "erase_draft", None, sample=13, **data["erase"])


def legacy_relearn(store, data):
    call = client(store, data["site"], False)
    enforce(call("inspect", OLD, 12)["state"] is None, "旧版重新显示已删除规则")
    deny(call, "adopt", OLD, sample=12, prior=data["paused_review"])
    call("adopt", OLD, 14, call("inspect", OLD, 14))
    (row,) = compare(call, OLD, 15)["drafts"]
    enforce(row.get("transfer") == "uncertain" and "option" not in row, "旧版重学后解除待核对限制")


steps = {
    f.__name__: f
    for f in (
        old_preview,
        teach_labels,
        downgrade,
        interrupted,
        restore_rule,
        retire,
        check_paused,
        erase,
        legacy_relearn,
        audit,
    )
}


def stage(store, operation, data):
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-draft-fields-",
        BEFORE_LABELS,
        "web_draft_lessons",
        {
            "old_preview": "legacy",
            "teach_labels": "active",
            "downgrade": "legacy",
            "interrupted": "active",
            "restore_rule": "legacy",
            "retire": "active",
            "check_paused": "legacy",
            "erase": "active",
            "legacy_relearn": "legacy",
            "audit": "active",
        },
        stage,
    )

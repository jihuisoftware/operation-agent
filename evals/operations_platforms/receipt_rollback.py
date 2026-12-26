"""Check immutable output evidence and local charges across a real plugin downgrade."""
import json

from package_upgrade import enforce
from version_steps import replay

BEFORE_COMPARISON = "38ee2beb09884b92558c10f909743470af9b1ca8"


def exercise(store, label, tokens, score, *, old=False):
    from agent import token_ledger
    from agent.token_tracking import close_task
    from plugins.operations import model, model_budget_ledger, model_budget_recovery, usage_context
    from plugins.operations.policy import local_day
    from plugins.operations.review_scores import VERSION

    version, policy = store.policy()
    day = local_day(policy)
    store.manual_run_id = label
    run = store.start_run(day, "content", "manual:" + label, version)
    key = model.reserve_call(store, policy, day, role="content")
    context = usage_context.begin(store, run, task_id=key)
    model_budget_recovery.attach(store, key, context, 0)
    attempt = token_ledger.Attempt(model="offline-model", provider="offline-provider", context=context)
    attempt.finish(normalized=dict(prompt_tokens=tokens-5, input_tokens=tokens-8,
                                   cache_read_tokens=3, cache_write_tokens=0, output_tokens=5, total_tokens=tokens))
    response = {"usage":{"total_tokens":tokens}, "cost":tokens/100, "currency":"CNY"}
    model_budget_ledger.settle(store, key, response, context, 0)
    close_task(context, "completed")
    review = dict(mode="score", rubric=VERSION, approved=True, policy_revision=1,
                  scores={"text":score, "visual":91})
    item = store.put("content", dict(title="离线样稿", body="不应从统计接口返回", production_input="f"*64,
                     day=day, version=version, ready=True, review_policy_revision=1, automatic_review=review))
    result = dict(ready=True, content_id=item, automatic_review=review, writing_state="generated")
    store.finish_run(run, "completed", **({} if old else {"result":result}))
    return run, item


def seed(store, data):
    version, policy = store.policy()
    policy.update(enabled=True, topic="隔离试验", goal="核对消耗")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    data["old"], _ = exercise(store, "sample-old", 50, 90, old=True)
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM sqlite_master WHERE name='run_outputs'").fetchone(), "旧版误用了新表")


def upgrade(store, data):
    from plugins.operations.run_comparison import compare

    data["first"], data["draft"] = exercise(store, "sample-A", 40, 91)
    data["second"], _ = exercise(store, "sample-B", 32, 91)
    legacy = compare(store, data["first"], data["old"])
    enforce(legacy["previous"]["output"] is None and "output_unknown" in legacy["change"]["flags"],
            "从旧稿件反推了历史产出")
    report = compare(store, data["second"], data["first"])
    enforce(report["change"]["tokens_each"] == "-8" and report["change"]["costs_each"] == {"CNY":"-0.08"},
            "同口径本地费用归属错误")
    enforce(all(v not in json.dumps(report, ensure_ascii=False)
                for v in ("offline-provider", "offline-model", "离线样稿", "f"*64, data["draft"])), "泄露原始样本")
    data["check"] = report


def rollback(store, data):
    from plugins.operations.run_receipts import read

    original = read(store, data["first"])["run"]
    enforce(original["usage"]["tokens"] == 40 and "output" not in original, "旧版没有正确回读用量")
    with store.connection() as db:
        db.execute("UPDATE objects SET data=json_set(data,'$.ready',json('false'),'$.body','旧版手动修改') "
                   "WHERE id=? AND kind='content'", (data["draft"],))
    data["during"], _ = exercise(store, "sample-rollback", 28, 87, old=True)


def audit(store, data):
    from plugins.operations.run_comparison import compare

    enforce(compare(store, data["second"], data["first"]) == data["check"], "原批次证据随编辑发生变化")
    low, _ = exercise(store, "sample-low", 24, 81)
    result = compare(store, low, data["first"])
    enforce(result["change"]["costs_each"] is None and "quality_lower" in result["change"]["flags"],
            "评分下降仍展示费用降幅")
    enforce(compare(store, data["during"])["current"]["output"] is None, "旧版回写被当作新版证据")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM run_outputs").fetchone()[0] == 3, "回退后出现重复产出记录")
        enforce(not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone(),
                "产生了外发动作")


def stage(store, operation, data):
    steps[operation](store, data)
    return data


steps = {step.__name__: step for step in (seed, upgrade, rollback, audit)}

if __name__ == "__main__":
    replay(__file__, "operations-receipts-rollback-", BEFORE_COMPARISON, "run_receipts", {
        "seed":"legacy", "upgrade":"active", "rollback":"legacy", "audit":"active",
    }, stage)

"""Daily cost uses completed operations stages, including the expense of unsuccessful work."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent import token_ledger
from plugins.operations import model, visual_usage
from plugins.operations.policy import DEFAULT, local_day
from plugins.operations.report import daily_report
from plugins.operations.store import Store


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="主题甲", goal="按任务核对成本")
    policy["modules"]["industry"] = True
    store.configure(policy, 0)
    store.manual_run_id = "batch_a"
    return store, policy, local_day(policy)


def generate(shop, monkeypatch, amount, currency="CNY", *, extra=None):
    store, policy, day = shop

    def complete(**kwargs):
        if extra:
            extra()
        usage = dict(total_tokens=12, cost=amount, currency=currency)
        token_ledger.Attempt().finish(normalized=dict(input_tokens=4, cache_read_tokens=5,
            cache_write_tokens=1, prompt_tokens=10, output_tokens=2, total_tokens=12))
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    monkeypatch.setattr("agent.auxiliary_client.call_llm", complete)
    model.generate(store, policy, day, "归纳", {})


def test_report_divides_all_stage_spend_by_completed_runs_not_calls(shop, monkeypatch):
    store, _, day = shop
    for index, state in enumerate(("completed", "failed", "completed")):
        run = store.start_run(day, "industry", f"manual:batch_a:{index}", 1)
        generate(shop, monkeypatch, 0.1)
        if index == 0:
            generate(shop, monkeypatch, 0.2, "usd")
        store.finish_run(run, state)
    # A separate manual batch on the same day must not subsidize this one.
    store.manual_run_id = "batch_b"
    run = store.start_run(day, "industry", "manual:batch_b:1", 1)
    generate(shop, monkeypatch, 90)
    store.finish_run(run, "completed")
    store.manual_run_id = "batch_a"
    report = daily_report(store, day)
    for text in (report["markdown"], store.objects("report_detail")[0]["markdown"]):
        assert "行业分析 · 完成 2/3 次" in text
        assert "已知 48 Token" in text and "输入 40（含缓存读取 20、写入 4），输出 8" in text
        assert "每次完成平均 24 Token，0.15 CNY、0.1 USD" in text


def test_missing_attempt_does_not_turn_final_price_into_task_cost(shop, monkeypatch):
    store, _, day = shop
    run = store.start_run(day, "industry", "manual:batch_a:1", 1)

    def failed():
        token_ledger.Attempt().finish(error=TimeoutError("private-message"))
        token_ledger.Attempt().finish(normalized={"total_tokens": 7}, error=ValueError())

    generate(shop, monkeypatch, 0.4, extra=failed)
    store.finish_run(run, "completed")
    text = daily_report(store, day)["markdown"]
    assert "已知 19 Token" in text and "请求 3 次，其中报错 2 次" in text
    assert "已知费用 0.4 CNY" in text and "用量待核对" in text and "费用待核对" in text
    assert "每次完成平均" not in text and "private-message" not in text


def test_image_attempt_is_charged_once_and_no_success_has_no_average(shop):
    store, _, day = shop
    run = store.start_run(day, "industry", "manual:batch_a:1", 1)
    store.event("image_call", dict(day=day, visual_set_id="art", attempt_id="first"))

    def image():
        token_ledger.Attempt().finish(normalized={"total_tokens": 8})
        return {"cost": 1, "currency": "USD"}

    visual_usage.call(store, {"id": "art"}, {"id": "first"}, image)
    store.finish_run(run, "interrupted")
    text = daily_report(store, day)["markdown"]
    assert "行业分析 · 完成 0/1 次" in text
    assert "图像生成 1 次" in text and "已知 8 Token" in text and "已知费用 1 USD" in text
    assert "每次完成平均" not in text


def test_delayed_image_with_partial_evidence_follows_original_run(shop):
    store, _, today = shop
    day = "2026-02-02"
    run = store.start_run(day, "industry", "manual:batch_a:1", 1)
    store.event("image_call", dict(day=today, visual_set_id="art", attempt_id="first"))

    def image():
        token_ledger.Attempt().finish(error=TimeoutError())
        token_ledger.Attempt().finish(normalized={"total_tokens": 8})
        return {"cost": 1, "currency": "USD"}

    visual_usage.call(store, {"id": "art"}, {"id": "first"}, image)
    store.finish_run(run, "completed")
    text = daily_report(store, day)["markdown"]
    assert "已知 Token 合计：8" in text and "已知 8 Token" in text
    assert "费用待核对" in text and "用量待核对" in text and "每次完成平均" not in text
    assert "图片生成" not in daily_report(store, today)["markdown"]


def test_mismatched_runtime_cannot_supply_breakdown_and_final_price_is_partial(shop, monkeypatch):
    store, _, day = shop
    run = store.start_run(day, "industry", "manual:batch_a:1", 1)
    generate(shop, monkeypatch, 0.12, extra=lambda: token_ledger.Attempt().finish(normalized={
        "prompt_tokens": 4, "input_tokens": 4, "output_tokens": 1, "total_tokens": 5}))
    store.finish_run(run, "completed")
    with token_ledger.connection(store.usage_db_path) as db:
        db.execute("UPDATE token_usage_tasks SET topic_id='other' WHERE run_id=?", (run,))
    text = daily_report(store, day)["markdown"]
    assert "请求明细不全" in text and "缓存读取" not in text
    assert "每次完成平均 17 Token" in text and "费用待核对" in text
    assert "每次完成平均 17 Token，0.12 CNY" not in text


def test_legacy_receipt_never_creates_zero_cost_completed_task(shop):
    store, _, day = shop
    run = store.start_run(day, "industry", "manual:batch_a:1", 1)
    store.event("usage", {"day": day, "tokens": {"total_tokens": 123}})
    store.finish_run(run, "completed")
    text = daily_report(store, day)["markdown"]
    assert "已知 Token 合计：123" in text and "已知 0 Token" not in text
    assert "每次完成平均" not in text
